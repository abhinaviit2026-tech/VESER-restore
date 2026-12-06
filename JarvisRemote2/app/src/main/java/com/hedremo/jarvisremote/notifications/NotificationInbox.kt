package com.hedremo.jarvisremote.notifications

import android.app.PendingIntent
import android.app.RemoteInput
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.provider.Telephony
import android.service.notification.StatusBarNotification
import androidx.core.app.NotificationManagerCompat
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.asSharedFlow
import org.json.JSONArray
import org.json.JSONObject
import java.security.MessageDigest

/**
 * Local notification inbox used by the always-on voice service.
 *
 * Message previews are kept in private app storage and capped. Direct-reply PendingIntents and
 * RemoteInputs remain in memory only: after a process restart, old messages stay readable but are
 * truthfully reported as non-actionable.
 */
class NotificationInbox internal constructor(context: Context) {

    private val appContext = context.applicationContext ?: context
    private val preferences = appContext.getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE)
    private val lock = Any()
    private val captured = MutableSharedFlow<InboxMessage>(extraBufferCapacity = 32)
    val newMessages = captured.asSharedFlow()
    private val storedMessages = loadMessages().toMutableList()
    private val replyHandles = LinkedHashMap<String, ReplyHandle>()
    private val recentFingerprints = LinkedHashMap<String, FingerprintRecord>()

    @Volatile
    private var listenerConnected = false

    fun setStealthInboxEnabled(enabled: Boolean): InboxStatus {
        preferences.edit().putBoolean(KEY_STEALTH_INBOX_ENABLED, enabled).apply()
        return status()
    }

    fun isStealthInboxEnabled(): Boolean =
        preferences.getBoolean(KEY_STEALTH_INBOX_ENABLED, false)

    fun status(): InboxStatus = synchronized(lock) {
        InboxStatus(
            notificationAccessGranted = NotificationManagerCompat
                .getEnabledListenerPackages(appContext)
                .contains(appContext.packageName),
            listenerConnected = listenerConnected,
            stealthInboxEnabled = isStealthInboxEnabled(),
            capturedMessageCount = storedMessages.size
        )
    }

    fun recentMessages(
        limit: Int = 10,
        appQuery: String? = null,
        senderQuery: String? = null,
        older: Int = 0,
    ): List<InboxMessage> = synchronized(lock) {
        storedMessages.asSequence()
            .filter { NotificationMessageMatcher.isMatch(it, senderQuery, appQuery) }
            .drop(older.coerceAtLeast(0))
            .take(limit.coerceIn(1, MAX_QUERY_MESSAGES))
            .map(::withLiveReplyState)
            .toList()
    }

    fun summarizeRecent(
        limit: Int = 5,
        appQuery: String? = null,
        senderQuery: String? = null
    ): String {
        val messages = recentMessages(limit, appQuery, senderQuery)
        if (messages.isEmpty()) {
            val currentStatus = status()
            return if (!currentStatus.notificationAccessGranted) {
                "No captured messages. Vesper's Notification Access is not enabled."
            } else {
                "No matching messages have been captured. Source-app notifications must remain enabled for Stealth Inbox to see them."
            }
        }
        return messages.joinToString("\n") { it.privacySafeSummary() }
    }

    fun reply(senderQuery: String, appQuery: String? = null, message: String, requireExact: Boolean = false): ReplyOutcome {
        val validation = validateReply(message)
        if (validation != null) return validation

        val selection = synchronized(lock) {
            NotificationMessageMatcher.select(
                messages = storedMessages.asSequence()
                    .filter { !requireExact || (senderQuery.isNotBlank() &&
                        normalizeForMatch(it.replyTarget) == normalizeForMatch(senderQuery)) }
                    .map(::withLiveReplyState).toList(),
                senderQuery = senderQuery,
                appQuery = appQuery
            )
        }
        if (selection.ambiguous.isNotEmpty()) {
            val choices = selection.ambiguous.joinToString { "${it.replyTarget} on ${it.app.displayName}" }
            return ReplyOutcome(
                status = ReplyStatus.AMBIGUOUS,
                message = "More than one recent conversation matches. Ask which one: $choices.",
                candidates = selection.ambiguous
            )
        }
        val selected = selection.selected ?: return ReplyOutcome(
            status = ReplyStatus.NOT_FOUND,
            message = "No recent message matches '$senderQuery'${appSuffix(appQuery)}. " +
                "The source app must be allowed to post notifications before Vesper can capture it."
        )
        if (selection.matchedGroupAuthorOnly) {
            return ReplyOutcome(
                status = ReplyStatus.NEEDS_GROUP_CONFIRMATION,
                message = "${selected.sender}'s message is inside the ${selected.replyTarget} group. " +
                    "Say the group name to confirm replying in that group.",
                target = selected
            )
        }
        return sendReply(selected, message)
    }

    fun replyToMessage(messageId: String, message: String): ReplyOutcome {
        val validation = validateReply(message)
        if (validation != null) return validation
        val target = synchronized(lock) {
            storedMessages.firstOrNull { it.id == messageId }?.let(::withLiveReplyState)
        } ?: return ReplyOutcome(
            status = ReplyStatus.NOT_FOUND,
            message = "That captured message is no longer in the recent inbox."
        )
        return sendReply(target, message)
    }

    fun clear() = synchronized(lock) {
        storedMessages.clear()
        replyHandles.clear()
        recentFingerprints.clear()
        preferences.edit().remove(KEY_MESSAGES_JSON).apply()
    }

    internal fun publish(message: InboxMessage) { captured.tryEmit(message) }

    internal fun setListenerConnected(connected: Boolean) {
        listenerConnected = connected
    }

    internal fun supportsPackage(packageName: String): Boolean =
        MessagingApp.fromPackageName(packageName, defaultSmsPackage()) != null

    internal fun capture(sbn: StatusBarNotification): CaptureResult {
        val parsed = NotificationCaptureParser.parse(sbn, defaultSmsPackage()) ?: return CaptureResult()
        return synchronized(lock) {
            val now = System.currentTimeMillis()
            recentFingerprints.entries.removeAll { now - it.value.capturedAtMs > DEDUPE_WINDOW_MS }
            val fingerprint = fingerprintOf(parsed)
            val duplicate = recentFingerprints[fingerprint]

            if (duplicate != null && now - duplicate.capturedAtMs <= DEDUPE_WINDOW_MS) {
                parsed.replyHandle?.let { handle ->
                    removeHandlesForNotification(handle.notificationKey)
                    replyHandles[duplicate.messageId] = handle
                }
                val existing = storedMessages.firstOrNull { it.id == duplicate.messageId }
                return@synchronized CaptureResult(
                    message = existing?.let(::withLiveReplyState),
                    wasDuplicate = true,
                    shouldDismiss = isStealthInboxEnabled() && parsed.replyHandle == null && sbn.isClearable
                )
            }

            val messageId = messageId(parsed, fingerprint)
            val message = InboxMessage(
                id = messageId,
                app = parsed.app,
                sender = parsed.sender,
                replyTarget = parsed.replyTarget,
                conversationTitle = parsed.conversationTitle,
                preview = parsed.preview,
                receivedAtMs = parsed.receivedAtMs,
                isGroupConversation = parsed.isGroupConversation,
                canReply = false
            )
            storedMessages.add(0, message)
            while (storedMessages.size > MAX_STORED_MESSAGES) {
                val removed = storedMessages.removeAt(storedMessages.lastIndex)
                replyHandles.remove(removed.id)
            }

            parsed.replyHandle?.let { handle ->
                removeHandlesForNotification(handle.notificationKey)
                replyHandles[messageId] = handle
            }
            recentFingerprints[fingerprint] = FingerprintRecord(messageId, now)
            persistMessagesLocked()

            CaptureResult(
                message = withLiveReplyState(message),
                shouldDismiss = isStealthInboxEnabled() && parsed.replyHandle == null && sbn.isClearable
            )
        }
    }

    private fun sendReply(target: InboxMessage, message: String): ReplyOutcome {
        val handle = synchronized(lock) { replyHandles.remove(target.id) }
            ?: return ReplyOutcome(
                status = ReplyStatus.UNSUPPORTED,
                message = "${target.app.displayName}'s notification for ${target.replyTarget} " +
                    "does not have a live Android Reply action. Open the app to reply.",
                target = target.copy(canReply = false)
            )

        return try {
            val fillInIntent = Intent()
            val results = Bundle().apply {
                handle.remoteInputs.forEach { putCharSequence(it.resultKey, message.trim()) }
            }
            RemoteInput.addResultsToIntent(handle.remoteInputs.toTypedArray(), fillInIntent, results)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                RemoteInput.setResultsSource(fillInIntent, RemoteInput.SOURCE_FREE_FORM_INPUT)
            }
            handle.pendingIntent.send(appContext, 0, fillInIntent)
            synchronized(lock) { replyHandles.remove(target.id) }
            ReplyOutcome(
                status = ReplyStatus.SENT,
                message = "Reply sent to ${target.replyTarget} on ${target.app.displayName}.",
                target = target
            )
        } catch (_: PendingIntent.CanceledException) {
            synchronized(lock) { replyHandles.remove(target.id) }
            ReplyOutcome(
                status = ReplyStatus.FAILED,
                message = "The notification reply action expired. Open ${target.app.displayName} to reply.",
                target = target.copy(canReply = false)
            )
        } catch (error: Exception) {
            ReplyOutcome(
                status = ReplyStatus.FAILED,
                message = "Android could not send the reply: ${error.message ?: error.javaClass.simpleName}.",
                target = target
            )
        }
    }

    private fun validateReply(message: String): ReplyOutcome? = when {
        message.isBlank() -> ReplyOutcome(ReplyStatus.INVALID_REQUEST, "The reply is empty.")
        message.length > MAX_REPLY_CHARS -> ReplyOutcome(
            ReplyStatus.INVALID_REQUEST,
            "The reply is too long; keep it under $MAX_REPLY_CHARS characters."
        )
        else -> null
    }

    private fun withLiveReplyState(message: InboxMessage): InboxMessage =
        message.copy(canReply = replyHandles.containsKey(message.id))

    private fun removeHandlesForNotification(notificationKey: String) {
        replyHandles.entries.removeAll { it.value.notificationKey == notificationKey }
    }

    private fun persistMessagesLocked() {
        val array = JSONArray()
        storedMessages.forEach { message ->
            array.put(JSONObject().apply {
                put("id", message.id)
                put("app", message.app.name)
                put("sender", message.sender)
                put("replyTarget", message.replyTarget)
                put("conversationTitle", message.conversationTitle ?: JSONObject.NULL)
                put("preview", message.preview)
                put("receivedAtMs", message.receivedAtMs)
                put("isGroupConversation", message.isGroupConversation)
            })
        }
        preferences.edit().putString(KEY_MESSAGES_JSON, array.toString()).apply()
    }

    private fun loadMessages(): List<InboxMessage> {
        val raw = preferences.getString(KEY_MESSAGES_JSON, null) ?: return emptyList()
        return runCatching {
            val array = JSONArray(raw)
            buildList {
                for (index in 0 until minOf(array.length(), MAX_STORED_MESSAGES)) {
                    val item = array.getJSONObject(index)
                    val app = runCatching { MessagingApp.valueOf(item.getString("app")) }.getOrNull()
                        ?: continue
                    add(
                        InboxMessage(
                            id = item.getString("id"),
                            app = app,
                            sender = item.getString("sender"),
                            replyTarget = item.getString("replyTarget"),
                            conversationTitle = item.optString("conversationTitle")
                                .takeUnless { item.isNull("conversationTitle") || it.isBlank() },
                            preview = item.getString("preview"),
                            receivedAtMs = item.getLong("receivedAtMs"),
                            isGroupConversation = item.optBoolean("isGroupConversation", false),
                            canReply = false
                        )
                    )
                }
            }
        }.getOrDefault(emptyList())
    }

    private fun fingerprintOf(parsed: ParsedMessageNotification): String = sha256(
        "${parsed.app.name}|${normalizeForMatch(parsed.replyTarget)}|" +
            "${normalizeForMatch(parsed.sender)}|${parsed.preview}"
    )

    private fun messageId(parsed: ParsedMessageNotification, fingerprint: String): String =
        sha256("${parsed.notificationKey}|${parsed.receivedAtMs}|$fingerprint").take(20)

    private fun sha256(value: String): String = MessageDigest.getInstance("SHA-256")
        .digest(value.toByteArray(Charsets.UTF_8))
        .joinToString("") { byte -> (byte.toInt() and 0xff).toString(16).padStart(2, '0') }

    private fun appSuffix(appQuery: String?): String =
        if (appQuery.isNullOrBlank()) "" else " on $appQuery"

    private fun defaultSmsPackage(): String? = runCatching {
        Telephony.Sms.getDefaultSmsPackage(appContext)
    }.getOrNull()

    internal data class CaptureResult(
        val message: InboxMessage? = null,
        val wasDuplicate: Boolean = false,
        val shouldDismiss: Boolean = false
    )

    private data class FingerprintRecord(val messageId: String, val capturedAtMs: Long)

    companion object {
        const val PREFERENCES_NAME = "vesper_notification_inbox"
        const val KEY_STEALTH_INBOX_ENABLED = "stealth_inbox_enabled"

        private const val KEY_MESSAGES_JSON = "messages_json"
        private const val MAX_STORED_MESSAGES = 80
        private const val MAX_QUERY_MESSAGES = 25
        private const val MAX_REPLY_CHARS = 4_000
        private const val DEDUPE_WINDOW_MS = 4_000L

        @Volatile
        private var instance: NotificationInbox? = null

        fun get(context: Context): NotificationInbox = instance ?: synchronized(this) {
            instance ?: NotificationInbox(context).also { instance = it }
        }
    }
}
