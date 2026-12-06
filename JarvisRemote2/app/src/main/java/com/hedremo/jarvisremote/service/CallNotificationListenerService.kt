package com.hedremo.jarvisremote.service

import android.app.Notification
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import android.util.Log
import com.hedremo.jarvisremote.memory.MemoryStore
import com.hedremo.jarvisremote.context.CapturedNotificationText
import com.hedremo.jarvisremote.context.GoogleMapsNavigationStatus
import com.hedremo.jarvisremote.context.GoogleMapsNavigationStatusReader
import com.hedremo.jarvisremote.context.PocketResult
import com.hedremo.jarvisremote.notifications.NotificationInbox
import com.hedremo.jarvisremote.voice.Announcer
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch

/**
 * Captures supported message notifications for Vesper's local inbox, observes Google Maps
 * navigation status, and preserves the existing incoming-call announcement path.
 *
 * Notification Access must remain enabled. Stealth Inbox means "capture, then dismiss"; Android
 * cannot expose a source-app notification that the user has disabled before it is posted.
 */
class CallNotificationListenerService : NotificationListenerService() {

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val memory by lazy { MemoryStore(applicationContext) }
    private val inbox by lazy { NotificationInbox.get(applicationContext) }
    private var announcer: Announcer? = null

    private val callPackages = setOf(
        "com.google.android.dialer",
        "com.samsung.android.incallui",
        "com.android.server.telecom",
        "com.android.dialer"
    )

    private var lastCallFingerprint: String? = null
    private var lastCallAtMs = 0L

    override fun onCreate() {
        super.onCreate()
        announcer = Announcer(applicationContext)
    }

    override fun onListenerConnected() {
        super.onListenerConnected()
        inbox.setListenerConnected(true)
        val active = activeNotifications.orEmpty()
        replaceMapsNotifications(active)
        active
            .filter { inbox.supportsPackage(it.packageName) }
            .forEach { handleMessageNotification(it, announce = false) }
        Log.i(TAG, "Notification listener connected")
    }

    override fun onListenerDisconnected() {
        inbox.setListenerConnected(false)
        clearMapsNotifications()
        super.onListenerDisconnected()
    }

    override fun onDestroy() {
        inbox.setListenerConnected(false)
        clearMapsNotifications()
        announcer?.shutdown()
        scope.cancel()
        super.onDestroy()
    }

    override fun onNotificationPosted(sbn: StatusBarNotification) {
        val packageName = sbn.packageName ?: return

        // Maps is status-only. Stealth Inbox must never cancel or announce navigation guidance.
        if (packageName == GoogleMapsNavigationStatusReader.GOOGLE_MAPS_PACKAGE) {
            captureMapsNotification(sbn)
            return
        }

        if (inbox.supportsPackage(packageName)) {
            handleMessageNotification(sbn)
            return
        }

        if (packageName in callPackages) {
            processDialerCallState(sbn)
            handleCallNotification(sbn)
        }
    }

    override fun onNotificationRemoved(sbn: StatusBarNotification) {
        val packageName = sbn.packageName ?: return
        if (packageName == GoogleMapsNavigationStatusReader.GOOGLE_MAPS_PACKAGE) {
            removeMapsNotification(sbn.key)
        }
        if (packageName in callPackages) {
            val controller = com.hedremo.jarvisremote.call.VesperCallController
            if (controller.callGeminiSession?.isActive == true ||
                controller.stateMachine.state.value != com.hedremo.jarvisremote.call.CallState.IDLE) {
                Log.i(TAG, "Dialer call notification removed -> ending call session")
                controller.onCallEnded()
            }
        }
    }

    private fun handleMessageNotification(sbn: StatusBarNotification, announce: Boolean = true) {
        val result = inbox.capture(sbn)
        val message = result.message ?: return

        // The reply PendingIntent/RemoteInput has already been retained by capture() at this point.
        if (result.shouldDismiss) {
            runCatching { cancelNotification(sbn.key) }
                .onFailure { Log.w(TAG, "Could not dismiss captured message notification", it) }
        }
        if (result.wasDuplicate) return
        if (announce) inbox.publish(message)

        // Stealth means silent capture. The user can ask Vesper for a summary through earbuds.
        if (announce && !inbox.isStealthInboxEnabled() &&
            !com.hedremo.jarvisremote.model.AssistantPreferences(this).pocketModeEnabled) {
            announcer?.speak(message.privacySafeSummary())
        }

        scope.launch {
            memory.add(
                kind = MemoryStore.Kind.MESSAGE,
                text = message.privacySafeSummary(maxPreviewChars = 240),
                source = message.replyTarget,
                timestampMs = message.receivedAtMs
            )
        }
    }

    private fun processDialerCallState(sbn: StatusBarNotification) {
        val notification = sbn.notification ?: return
        val extras = notification.extras ?: return

        // 1. Capture hangup PendingIntent from notification actions
        val actions = notification.actions.orEmpty()
        for (action in actions) {
            val actionTitle = action.title?.toString()?.lowercase() ?: ""
            if (actionTitle.contains("hang up") || actionTitle.contains("end call") || 
                actionTitle.contains("end") || actionTitle.contains("disconnect") || 
                actionTitle.contains("decline")) {
                com.hedremo.jarvisremote.call.VesperCallController.hangupPendingIntent = action.actionIntent
                Log.d(TAG, "Captured dialer hangup action PendingIntent: ${action.title}")
                break
            }
        }

        // 2. Only check for answer if Vesper initiated or requested an outgoing call
        val sm = com.hedremo.jarvisremote.call.VesperCallController.stateMachine
        val currentState = sm.state.value
        val isWaitingForAnswer = currentState == com.hedremo.jarvisremote.call.CallState.OUTGOING_REQUESTED ||
                                 currentState == com.hedremo.jarvisremote.call.CallState.DIALING ||
                                 currentState == com.hedremo.jarvisremote.call.CallState.RINGING

        if (!isWaitingForAnswer) return

        // 3. Detect whether the call is answered / ongoing in the native dialer
        val text = extras.getCharSequence(Notification.EXTRA_TEXT)?.toString().orEmpty()
        val title = extras.getCharSequence(Notification.EXTRA_TITLE)?.toString().orEmpty()
        val showChronometer = extras.getBoolean(Notification.EXTRA_SHOW_CHRONOMETER, false)
        val combined = "$title $text".lowercase()

        val isDialing = combined.contains("calling") || combined.contains("dialing") || 
                        combined.contains("connecting") || combined.contains("ringing")
        
        val hasTimer = text.matches(Regex(".*\\d{1,2}:\\d{2}.*")) || title.matches(Regex(".*\\d{1,2}:\\d{2}.*"))
        val hasOngoingKeyword = combined.contains("ongoing") || combined.contains("in progress") || 
                                combined.contains("active call") || combined.contains("connected")

        val isAnswered = (showChronometer && !isDialing) || hasTimer || (hasOngoingKeyword && !isDialing)

        if (isAnswered) {
            Log.i(TAG, "Call answer detected via native dialer notification! Starting AI session...")
            com.hedremo.jarvisremote.call.VesperCallController.onCallConnected()
        }
    }

    private fun handleCallNotification(sbn: StatusBarNotification) {
        val extras = sbn.notification?.extras ?: return
        val title = extras.getCharSequence(Notification.EXTRA_TITLE)?.toString()?.trim().orEmpty()
        val text = extras.getCharSequence(Notification.EXTRA_TEXT)?.toString()?.trim().orEmpty()
        if (title.isBlank() && text.isBlank()) return
        if (isCallNoise(title, text)) return

        val now = System.currentTimeMillis()
        val fingerprint = "${sbn.packageName}|$title|$text"
        if (fingerprint == lastCallFingerprint && now - lastCallAtMs < CALL_DEDUPE_MS) return
        lastCallFingerprint = fingerprint
        lastCallAtMs = now

        val who = title.ifBlank { "someone" }
        val summary = "Incoming call from $who"
        announcer?.speak("$summary.")
        scope.launch {
            memory.add(MemoryStore.Kind.MESSAGE, summary, who, now)
        }
    }

    private fun isCallNoise(title: String, text: String): Boolean {
        val combined = "$title $text".lowercase()
        return combined.contains("call in progress") || combined.contains("ongoing call")
    }

    companion object {
        private const val TAG = "VesperNotif"
        private const val CALL_DEDUPE_MS = 4_000L

        private val mapsLock = Any()
        private val mapsNotificationsByKey = LinkedHashMap<String, CapturedNotificationText>()

        /** Voice service entry point for the latest Maps turn exposed by its notification. */
        fun navigationStatus(): PocketResult<GoogleMapsNavigationStatus> = synchronized(mapsLock) {
            GoogleMapsNavigationStatusReader.readCaptured(mapsNotificationsByKey.values.toList())
        }

        private fun captureMapsNotification(notification: StatusBarNotification) = synchronized(mapsLock) {
            mapsNotificationsByKey[notification.key] = GoogleMapsNavigationStatusReader.capture(notification)
        }

        private fun removeMapsNotification(notificationKey: String) = synchronized(mapsLock) {
            mapsNotificationsByKey.remove(notificationKey)
        }

        private fun replaceMapsNotifications(notifications: Array<out StatusBarNotification>) = synchronized(mapsLock) {
            mapsNotificationsByKey.clear()
            notifications
                .filter { it.packageName == GoogleMapsNavigationStatusReader.GOOGLE_MAPS_PACKAGE }
                .forEach { mapsNotificationsByKey[it.key] = GoogleMapsNavigationStatusReader.capture(it) }
        }

        private fun clearMapsNotifications() = synchronized(mapsLock) {
            mapsNotificationsByKey.clear()
        }
    }
}
