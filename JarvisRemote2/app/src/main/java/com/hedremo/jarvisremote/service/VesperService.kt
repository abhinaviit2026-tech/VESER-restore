package com.hedremo.jarvisremote.service

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.util.Log
import androidx.core.app.ActivityCompat
import androidx.core.app.NotificationCompat
import com.hedremo.jarvisremote.context.CurrentLocationReader
import com.hedremo.jarvisremote.context.GoogleMapsNavigator
import com.hedremo.jarvisremote.context.MapsNavigationRequest
import com.hedremo.jarvisremote.context.MapsTravelMode
import com.hedremo.jarvisremote.context.NearbyPlace
import com.hedremo.jarvisremote.context.NearbyPlaceQuery
import com.hedremo.jarvisremote.context.NearbyPlacesClient
import com.hedremo.jarvisremote.context.PocketDeviceStatusReader
import com.hedremo.jarvisremote.context.PocketResult
import com.hedremo.jarvisremote.MainActivity
import com.hedremo.jarvisremote.gemini.GeminiConfig
import com.hedremo.jarvisremote.gemini.GeminiLiveClient
import com.hedremo.jarvisremote.gemini.GeminiToolDefinitions
import com.hedremo.jarvisremote.memory.MemoryStore
import com.hedremo.jarvisremote.model.AssistantPreferences
import com.hedremo.jarvisremote.network.NetworkManager
import com.hedremo.jarvisremote.notifications.NotificationInbox
import com.hedremo.jarvisremote.notifications.PocketSocial
import com.hedremo.jarvisremote.social.AndroidSocialBrowser
import com.hedremo.jarvisremote.phone.LockGuard
import com.hedremo.jarvisremote.phone.DeviceConnectivityController
import com.hedremo.jarvisremote.phone.PhoneActionExecutor
import com.hedremo.jarvisremote.security.SecureKeyStore
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject

/**
 * Vesper's background engine. No screen UI — the only visible presence is the persistent
 * notification. When started, it opens a silent Gemini Live session (mic captured via AudioRecord,
 * no beeps, no restart loop), streams audio, speaks replies, executes phone actions through tool
 * calls, and reads/writes its on-device memory. The session runs while the phone is locked; any
 * phone action while locked is deferred to a biometric prompt surfaced by MainActivity.
 *
 * (An always-on wake word like "Vesper" needs a dedicated offline hotword engine, e.g. Picovoice
 * Porcupine — Android's SpeechRecognizer is not suitable for it and emits the system beep on every
 * restart, so it is intentionally not used here.)
 */
class VesperService : Service() {

    companion object {
        const val ACTION_START = "com.hedremo.jarvisremote.VESPER_START"
        const val ACTION_STOP = "com.hedremo.jarvisremote.VESPER_STOP"
        const val ACTION_PENDING_PHONE_ACTION = "com.hedremo.jarvisremote.VESPER_PENDING_ACTION"
        const val ACTION_PLACE_CALL = "com.hedremo.jarvisremote.action.PLACE_CALL"

        private const val CHANNEL_ID = "vesper_channel"
        private const val NOTIF_ID = 2001

        /** Set by MainActivity when it wants to run a phone action that was deferred for biometrics. */
        @Volatile var pendingLockedAction: (() -> Unit)? = null
    }

    private val TAG = "VesperService"
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    private lateinit var memory: MemoryStore
    private lateinit var keyStore: SecureKeyStore
    private lateinit var lockGuard: LockGuard
    private lateinit var phoneActions: PhoneActionExecutor
    private lateinit var connectivity: DeviceConnectivityController
    private lateinit var contactBook: com.hedremo.jarvisremote.phone.ContactBook
    private lateinit var youtube: com.hedremo.jarvisremote.phone.YouTubeClient
    private lateinit var gemini: GeminiLiveClient
    private lateinit var notificationInbox: NotificationInbox
    private lateinit var pocketSocial: PocketSocial
    private lateinit var assistantPreferences: AssistantPreferences
    private lateinit var deviceStatusReader: PocketDeviceStatusReader
    private lateinit var mapsNavigator: GoogleMapsNavigator
    private lateinit var currentLocationReader: CurrentLocationReader
    private lateinit var nearbyPlacesClient: NearbyPlacesClient
    private var lastNearbyPlace: NearbyPlace? = null

    private var inConversation = false
    private var shouldKeepListening = false
    private var reconnectAttempt = 0
    private var reconnectJob: Job? = null

    override fun onCreate() {
        super.onCreate()
        memory = MemoryStore(applicationContext)
        contactBook = com.hedremo.jarvisremote.phone.ContactBook(applicationContext)
        keyStore = SecureKeyStore(applicationContext)
        youtube = com.hedremo.jarvisremote.phone.YouTubeClient(apiKeyProvider = { keyStore.getYouTubeKey() })
        lockGuard = LockGuard(applicationContext)
        phoneActions = PhoneActionExecutor(applicationContext)
        connectivity = DeviceConnectivityController(applicationContext)
        gemini = GeminiLiveClient(applicationContext, apiKeyProvider = { keyStore.getApiKey() })
        notificationInbox = NotificationInbox.get(applicationContext)
        pocketSocial = PocketSocial(applicationContext, notificationInbox)
        pocketSocial.observe(scope) { keyStore.getApiKey() }
        assistantPreferences = AssistantPreferences(applicationContext)
        deviceStatusReader = PocketDeviceStatusReader(applicationContext)
        mapsNavigator = GoogleMapsNavigator(applicationContext)
        currentLocationReader = CurrentLocationReader(applicationContext)
        nearbyPlacesClient = NearbyPlacesClient(apiKeyProvider = { keyStore.getMapsKey() })
        deviceStatusReader.startBluetoothBatteryMonitoring()

        createChannel()
        com.hedremo.jarvisremote.call.VesperCallController.init(applicationContext)
        setupCallAIIntegration()
        startAssistantForeground("Vesper is standing by")
        observeGemini()
    }

    // ── Call AI Integration ─────────────────────────────────────────────────────

    /** Track whether the main Gemini mic was active before a call paused it. */
    private var mainMicWasActive = false

    /**
     * Wire up [VesperCallController] with the Gemini API key and event callbacks so it can
     * start its own dedicated Gemini Live session for phone calls, while this service coordinates
     * pausing/resuming the main Vesper assistant session.
     */
    private fun setupCallAIIntegration() {
        val callController = com.hedremo.jarvisremote.call.VesperCallController

        // Provide the API key so CallGeminiSession can open its own WebSocket
        callController.apiKeyProvider = { keyStore.getApiKey() }

        // React to call AI events
        callController.onCallAIEvent = { event ->
            when (event) {
                is com.hedremo.jarvisremote.call.CallGeminiSession.Event.Started -> {
                    // Pause the main Gemini mic — only one AudioRecord at a time on most devices
                    mainMicWasActive = gemini.isConnected
                    gemini.stopMic()
                    updateNotification("📞 Vesper is on a call — AI agent active")
                    Log.i(TAG, "Call AI started — main Gemini mic paused")
                }

                is com.hedremo.jarvisremote.call.CallGeminiSession.Event.Speaking -> {
                    updateNotification("📞 Vesper is speaking to caller")
                }

                is com.hedremo.jarvisremote.call.CallGeminiSession.Event.Listening -> {
                    updateNotification("📞 Vesper is listening to caller")
                }

                is com.hedremo.jarvisremote.call.CallGeminiSession.Event.Transcript -> {
                    val prefix = if (event.fromCaller) "Caller" else "Vesper"
                    updateNotification("📞 $prefix: ${event.text.take(50)}")
                }

                is com.hedremo.jarvisremote.call.CallGeminiSession.Event.MessageTaken -> {
                    // Store the caller's message in Vesper's memory
                    scope.launch {
                        memory.add(
                            kind = MemoryStore.Kind.NOTE,
                            text = "Phone message from ${event.callerName}: ${event.message}",
                            source = event.callerName,
                            timestampMs = System.currentTimeMillis()
                        )
                    }
                    updateNotification("📞 Message saved from ${event.callerName}")
                }

                is com.hedremo.jarvisremote.call.CallGeminiSession.Event.TransferRequested -> {
                    updateNotification("📞 ${event.reason} — pick up the phone!")
                    // TODO: Vibrate or play alert sound to get user's attention
                }

                is com.hedremo.jarvisremote.call.CallGeminiSession.Event.HangupRequested -> {
                    updateNotification("📞 Call ending: ${event.reason}")
                }

                is com.hedremo.jarvisremote.call.CallGeminiSession.Event.Error -> {
                    updateNotification("📞 Call AI error: ${event.message}")
                    Log.e(TAG, "Call AI error: ${event.message}")
                }

                is com.hedremo.jarvisremote.call.CallGeminiSession.Event.Ended -> {
                    // Resume the main Gemini mic now that the call is done
                    if (mainMicWasActive && gemini.isConnected) {
                        try {
                            gemini.startMic()
                            Log.i(TAG, "Call ended — main Gemini mic resumed")
                        } catch (e: SecurityException) {
                            Log.w(TAG, "Could not resume mic after call: ${e.message}")
                        }
                    }
                    updateNotification("Vesper is listening...")

                    // Inform the main Gemini session about the call
                    val callInfo = callController.stateMachine.currentCallInfo
                    val summary = "Phone call with ${callInfo?.contactName ?: "unknown"} has ended."
                    if (gemini.isConnected) {
                        gemini.sendText("[system] $summary")
                    }
                    scope.launch {
                        memory.add(
                            kind = MemoryStore.Kind.TASK,
                            text = summary,
                            source = callInfo?.contactName ?: "phone_call",
                            timestampMs = System.currentTimeMillis()
                        )
                    }
                }
            }
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                shouldKeepListening = false
                reconnectJob?.cancel()
                stopSelf()
                return START_NOT_STICKY
            }
            ACTION_PENDING_PHONE_ACTION -> {
                pendingLockedAction?.invoke()
                pendingLockedAction = null
            }
            ACTION_PLACE_CALL -> {
                val number = intent.getStringExtra("number") ?: ""
                val contact = intent.getStringExtra("contact") ?: number
                val openingMessage = intent.getStringExtra("opening_message")
                if (number.isNotBlank()) {
                    com.hedremo.jarvisremote.call.VesperCallController.placeCall(
                        context = applicationContext,
                        number = number,
                        contactName = contact,
                        openingMessage = openingMessage
                    )
                }
            }
            else -> {
                shouldKeepListening = true
                startConversation()
            }
        }
        return START_STICKY
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        shouldKeepListening = false
        reconnectJob?.cancel()
        super.onDestroy()
        gemini.disconnect()
        deviceStatusReader.close()
        scope.cancel()
    }

    private fun hasMic(): Boolean =
        ActivityCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED

    // ── Conversation (Gemini Live) ──────────────────────────────────────────────

    /** Open a silent Gemini Live session and stream mic audio. No beeps, no restart loop. */
    private fun startConversation() {
        if (inConversation) return
        if (!hasMic()) { updateNotification("Microphone permission needed"); return }
        inConversation = true
        updateNotification("Vesper is listening…")
        scope.launch {
            if (!keyStore.hasApiKey()) {
                updateNotification("Add your Gemini API key in Settings")
                inConversation = false
                shouldKeepListening = false
                return@launch
            }
            val memoryBlock = memory.asContextBlock()
            val pocketInstruction = if (assistantPreferences.pocketModeEnabled) {
                "\n\nPOCKET MODE: Audio may include private ambient conversation. Stay silent and do " +
                    "not call any tool unless the user explicitly addresses you as 'Vesper' in that request."
            } else ""
            val systemInstruction = GeminiConfig.SYSTEM_INSTRUCTION +
                "\n\nHere is your current memory:\n" + memoryBlock + pocketInstruction
            gemini.connect(systemInstruction, GeminiToolDefinitions.toolsJson())
        }
    }

    private fun observeGemini() {
        scope.launch {
            gemini.events.collect { event ->
                when (event) {
                    is GeminiLiveClient.Event.Opened -> {
                        reconnectAttempt = 0
                        reconnectJob?.cancel()
                        try {
                            if (hasMic()) gemini.startMic()
                        } catch (_: SecurityException) {
                            updateNotification("Microphone permission was revoked")
                        }
                        updateNotification("Vesper is listening...")
                    }
                    is GeminiLiveClient.Event.ToolCall -> handleToolCall(event)
                    is GeminiLiveClient.Event.SpeakingStarted -> {
                        if (GeminiLiveClient.liveSpeaking) {
                            updateNotification("Vesper is speaking")
                        }
                    }
                    is GeminiLiveClient.Event.SpeakingFinished -> {
                        if (!GeminiLiveClient.liveSpeaking) {
                            updateNotification("Vesper is listening...")
                        }
                    }
                    is GeminiLiveClient.Event.Transcript -> {
                        if (!event.fromUser) updateNotification("Vesper: ${event.text.take(60)}")
                    }
                    is GeminiLiveClient.Event.Error -> {
                        updateNotification("Vesper: ${event.message}")
                        inConversation = false
                        gemini.disconnect()
                        scheduleReconnect()
                    }
                    is GeminiLiveClient.Event.Closed -> {
                        inConversation = false
                        gemini.disconnect()
                        scheduleReconnect()
                    }
                    is GeminiLiveClient.Event.TurnComplete -> { /* playback idle updates status */ }
                }
            }
        }
    }

    private fun handleToolCall(call: GeminiLiveClient.Event.ToolCall) {
        scope.launch {
            val result = dispatchTool(call.name, call.args)
            gemini.sendToolResponse(call.callId, call.name, result)
        }
    }

    private suspend fun dispatchTool(name: String, args: JSONObject): JSONObject {
        fun ok(msg: String) = JSONObject().put("result", msg)
        fun locked(what: String) = JSONObject()
            .put("result", "The phone is locked. Ask the user to confirm with their fingerprint to $what.")

        return when (name) {
            "remember_store" -> {
                memory.add(
                    kind = MemoryStore.Kind.NOTE,
                    text = args.optString("text"),
                    source = args.optString("source", "user"),
                    timestampMs = nowMs()
                )
                ok("Stored in memory.")
            }
            "remember_recall" -> {
                val hits = memory.search(args.optString("query"))
                if (hits.isEmpty()) ok("Nothing found in memory.")
                else ok(hits.joinToString("\n") { "(${it.source}) ${it.text}" })
            }
            "pocket_social", "send_whatsapp" -> {
                val platform = if (name == "send_whatsapp") "whatsapp" else args.optString("platform")
                val app = PocketSocial.messagingApp(platform) ?: return ok("Choose WhatsApp or Instagram.")
                val action = if (name == "send_whatsapp") "message" else args.optString("action")
                val contact = args.optString("contact")
                when (action) {
                    "history", "message" -> {
                        try {
                            val resolved = pocketSocial.resolveWeb(app, contact)
                            val result = if (action == "history") AndroidSocialBrowser.history(
                                this, app, resolved, args.optInt("older").coerceIn(0, 60)
                            ) else AndroidSocialBrowser.send(this, app, resolved, args.optString("message"))
                            ok(result)
                        } catch (cancelled: kotlinx.coroutines.CancellationException) {
                            throw cancelled
                        } catch (error: Exception) {
                            ok(error.message ?: "The Android web chat did not complete the request.")
                        }
                    }
                    "begin" -> ok(pocketSocial.begin(app, contact, args.optInt("duration_minutes", 2)))
                    "end" -> ok(pocketSocial.stop(app))
                    else -> ok("Choose history, message, begin, or end.")
                }
            }
            "cover_chats" -> {
                if (!args.optBoolean("enabled")) return ok(pocketSocial.stop())
                val replies = listOf("whatsapp", "instagram").mapNotNull { platform ->
                    val contact = args.optString("${platform}_contact").trim()
                    if (contact.isBlank()) null else pocketSocial.begin(
                        checkNotNull(PocketSocial.messagingApp(platform)), contact, args.optInt("duration_minutes", 2)
                    )
                }
                ok(replies.joinToString("\n").ifBlank { "Name the WhatsApp or Instagram contact first." })
            }
            "send_pc_command" -> {
                val reply = NetworkManager.sendCommand(args.optString("command"))
                reply.fold(onSuccess = { ok(it) }, onFailure = { ok("PC error: ${it.message}") })
            }
            "read_screen" -> {
                val text = com.hedremo.jarvisremote.service.ScreenReaderService.readCurrentScreen()
                if (text == null) ok("I can't read the screen yet — enable my Screen Reader in Accessibility settings.")
                else ok("Here's what's on screen:\n$text")
            }
            "check_messages" -> {
                val appQuery = args.optString("app")
                val app = PocketSocial.messagingApp(appQuery)
                val sender = args.optString("sender")
                val limit = args.optInt("limit", 4).coerceIn(1, 6)
                ok(if (app == null && appQuery.isNotBlank()) {
                    notificationInbox.summarizeRecent(limit, appQuery, sender.ifBlank { null })
                } else pocketSocial.history(app, sender, limit = limit))
            }
            "reply_to_message" -> {
                val app = PocketSocial.messagingApp(args.optString("app"))
                val outcome = if (app != null) pocketSocial.reply(
                    app, args.optString("sender"), args.optString("message")
                ) else notificationInbox.reply(
                    senderQuery = args.optString("sender"),
                    appQuery = args.optString("app").ifBlank { null },
                    message = args.optString("message")
                )
                if (outcome.wasSent) {
                    memory.add(
                        MemoryStore.Kind.TASK,
                        "Notification reply: ${args.optString("message")}",
                        outcome.target?.replyTarget ?: "recent conversation",
                        nowMs()
                    )
                }
                JSONObject()
                    .put("result", outcome.message)
                    .put("status", outcome.status.name)
                    .put("sent", outcome.wasSent)
            }
            "set_stealth_inbox" -> {
                val enabled = args.optBoolean("enabled")
                val status = notificationInbox.setStealthInboxEnabled(enabled)
                val state = if (enabled) "enabled" else "disabled"
                ok("Stealth Inbox is $state. ${status.limitation}")
            }
            "get_device_status" -> ok(deviceStatusReader.readDeviceStatus().message)
            "navigation_status" -> ok(CallNotificationListenerService.navigationStatus().message)
            "start_navigation" -> {
                val requestedDestination = args.optString("destination").trim()
                val remembered = lastNearbyPlace
                val destination = requestedDestination.ifBlank { remembered?.displayName.orEmpty() }
                val placeId = remembered
                    ?.takeIf { requestedDestination.isBlank() || it.displayName.equals(destination, ignoreCase = true) }
                    ?.id
                    ?.ifBlank { null }
                val result = mapsNavigator.startNavigation(
                    MapsNavigationRequest(
                        destination = destination,
                        travelMode = parseTravelMode(args.optString("mode")),
                        destinationPlaceId = placeId,
                        avoidTolls = args.optBoolean("avoid_tolls"),
                        avoidHighways = args.optBoolean("avoid_highways")
                    )
                )
                ok(result.message)
            }
            "find_nearby" -> findNearby(args)
            "place_call" -> {
                val contact = args.optString("contact")
                val openingMessage = args.optString("opening_message").ifBlank { null }
                val conversationMode = args.optBoolean("conversation_mode", true)
                // Resolve contact
                val number = contactBook.findNumber(contact)
                    ?: phoneNumberForContact(contact)
                if (number.isNullOrBlank()) {
                    return ok("I don't have a number for $contact. Save it in Contacts first.")
                }
                // Check lock guard
                if (lockGuard.isDeviceLocked()) {
                    requestBiometricThen(name, args.apply {
                        put("resolved_number", number)
                        put("resolved_name", contact)
                    })
                    return locked("place a call")
                }
                // Place the call with opening message
                com.hedremo.jarvisremote.call.VesperCallController.placeCall(
                    context = applicationContext,
                    number = number,
                    contactName = contact,
                    openingMessage = openingMessage
                )
                ok("Calling $contact" + if (openingMessage != null) ". Will deliver your message when they answer." else ".")
            }
            "answer_incoming_call" -> {
                com.hedremo.jarvisremote.call.VesperCallController.answerCall()
                ok("Answering the call.")
            }
            "end_phone_call" -> {
                com.hedremo.jarvisremote.call.VesperCallController.endCall()
                ok("Call ended.")
            }
            "get_call_status" -> {
                val sm = com.hedremo.jarvisremote.call.VesperCallController.stateMachine
                val info = sm.currentCallInfo
                val state = sm.currentState.value
                val result = JSONObject().apply {
                    put("state", state.name)
                    put("contact", info?.contactName ?: "unknown")
                    put("number", info?.phoneNumber ?: "")
                    put("direction", info?.direction?.name ?: "")
                    put("duration_seconds", if (info?.connectTime != null) 
                        (System.currentTimeMillis() - info.connectTime) / 1000 else 0)
                }
                JSONObject().put("result", result.toString())
            }
            // Saved-contact calls and media playback are explicitly allowed in Pocket Mode.
            "call_contact" -> {
                val who = args.optString("name_or_number")
                val number = contactBook.findNumber(who)
                    ?: return ok("I don't have a number saved for $who. Add it on the Contacts page first.")
                args.put("resolved_number", number)
                args.put("resolved_name", who)
                runPhoneAction(name, args)
            }
            "play_music" -> runPhoneAction(name, args)
            // Phone actions require the device to be unlocked.
            "open_app", "play_video", "open_play_store", "set_connectivity" -> {
                // Resolve a saved-contact number ahead of routing (needs a suspend lookup).
                if (name == "play_video") {
                    val channel = args.optString("channel")
                    val query = args.optString("query")
                    val video = if (channel.isNotBlank()) youtube.latestFromChannel(channel)
                                else youtube.topVideo(query)
                    if (video != null) {
                        args.put("resolved_video_id", video.id)
                        args.put("resolved_video_title", video.title)
                    }
                    // If null (no YouTube key or not found), playVideo falls back to search.
                }
                if (lockGuard.isDeviceLocked()) {
                    requestBiometricThen(name, args)
                    locked(name.replace('_', ' '))
                } else {
                    runPhoneAction(name, args)
                }
            }
            else -> ok("Unknown action: $name")
        }
    }

    private fun runPhoneAction(name: String, args: JSONObject): JSONObject {
        fun ok(msg: String) = JSONObject().put("result", msg)
        return when (name) {
            "open_app" -> ok(resultMsg(phoneActions.openApp(args.optString("app_name"))))
            "open_play_store" -> ok(resultMsg(phoneActions.openPlayStore(args.optString("app_name"))))
            "call_contact" -> ok(resultMsg(phoneActions.placeCall(
                number = args.optString("resolved_number"),
                displayName = args.optString("resolved_name", args.optString("name_or_number"))
            )))
            "play_music" -> ok(resultMsg(phoneActions.playMusic(args.optString("query"), args.optString("app"))))
            "play_video" -> ok(resultMsg(phoneActions.playVideo(
                query = args.optString("query"),
                videoId = args.optString("resolved_video_id").ifBlank { null }
            )))
            "send_whatsapp" -> {
                val contact = args.optString("contact")
                val message = args.optString("message")
                val number = args.optString("resolved_number").ifBlank { null }

                if (!WhatsAppAccessibilityService.isRunning()) {
                    return ok("I can't drive WhatsApp yet — turn on my Accessibility service in Settings, then ask again.")
                }

                Log.i(TAG, "send_whatsapp -> contact=$contact number=${number?.takeLast(4)} msgLen=${message.length}")
                WhatsAppAccessibilityService.request(
                    svcContext = applicationContext,
                    phoneOrNull = number,
                    contact = contact,
                    message = message
                ) { success, resultMsg ->
                    Log.i(TAG, "send_whatsapp result: success=$success msg=$resultMsg")
                    updateNotification(resultMsg)
                    // Feed the REAL outcome back as a system-style note so Gemini reports it truthfully
                    // instead of assuming success.
                    gemini.sendText("[system] WhatsApp send result: $resultMsg")
                    if (success) scope.launch {
                        memory.add(MemoryStore.Kind.TASK, "Sent WhatsApp to $contact: $message", contact, nowMs())
                    }
                }
                // Honest interim status; the real result follows via the callback above.
                ok("Opening WhatsApp and trying to send your message to $contact. I'll tell you if it doesn't go through.")
            }
            "set_connectivity" -> {
                val target = args.optString("target")
                val enabled = args.optBoolean("enabled")
                val status = connectivity.set(target, enabled) { _, message ->
                    updateNotification(message)
                    gemini.sendText("[system] Phone connectivity result: $message")
                }
                ok(status)
            }
            else -> ok("Unknown action.")
        }
    }

    /** Look up a contact's phone number (digits only, no '+') for a wa.me deep link. */
    private fun phoneNumberForContact(contact: String): String? {
        if (contact.isBlank()) return null
        // If the caller already gave a number, use it.
        val asNumber = contact.filter { it.isDigit() }
        if (asNumber.length in 7..15 && contact.count { it.isDigit() } >= contact.length - 3) return asNumber

        return try {
            val uri = android.net.Uri.withAppendedPath(
                android.provider.ContactsContract.CommonDataKinds.Phone.CONTENT_FILTER_URI,
                android.net.Uri.encode(contact)
            )
            contentResolver.query(
                uri,
                arrayOf(android.provider.ContactsContract.CommonDataKinds.Phone.NUMBER),
                null, null, null
            )?.use { c ->
                if (c.moveToFirst()) c.getString(0)?.filter { it.isDigit() || it == '+' }?.removePrefix("+")
                else null
            }
        } catch (e: SecurityException) {
            null   // READ_CONTACTS not granted; fall back to best-effort (chat picker).
        } catch (e: Exception) {
            null
        }
    }

    private fun resultMsg(r: PhoneActionExecutor.Result): String = when (r) {
        is PhoneActionExecutor.Result.Success -> r.message
        is PhoneActionExecutor.Result.Failure -> r.reason
    }

    private suspend fun findNearby(args: JSONObject): JSONObject {
        fun result(message: String) = JSONObject().put("result", message)
        val locationModeError = setForegroundLocationMode(enabled = true)
        if (locationModeError != null) return result(locationModeError)
        try {
            val location = currentLocationReader.getCurrentLocation()
            if (location !is PocketResult.Success) return result(location.message)

            val searchResult = nearbyPlacesClient.search(
                NearbyPlaceQuery(
                    query = args.optString("query"),
                    latitude = location.value.latitude,
                    longitude = location.value.longitude,
                    radiusMeters = args.optDouble("radius_m", 2_000.0).coerceIn(50.0, 50_000.0),
                    maxResults = args.optInt("max_results", 5).coerceIn(1, 10),
                    languageCode = java.util.Locale.getDefault().language
                )
            )
            if (searchResult !is PocketResult.Success) return result(searchResult.message)

            val nearest = searchResult.value.nearest
            lastNearbyPlace = nearest
            return result(searchResult.message).apply {
                nearest?.let {
                    put("nearest_name", it.displayName)
                    put("nearest_place_id", it.id)
                    put("nearest_distance_m", it.distanceMeters)
                }
            }
        } finally {
            setForegroundLocationMode(enabled = false)
        }
    }

    private fun parseTravelMode(raw: String): MapsTravelMode = when (
        raw.trim().lowercase().replace('-', '_').replace(' ', '_')
    ) {
        "walking", "walk" -> MapsTravelMode.WALKING
        "bicycling", "bicycle", "cycle" -> MapsTravelMode.BICYCLING
        "two_wheeler", "bike", "motorbike", "motorcycle" -> MapsTravelMode.TWO_WHEELER
        "transit", "public_transport", "bus", "train" -> MapsTravelMode.TRANSIT
        else -> MapsTravelMode.DRIVING
    }

    /** Stash the action and open MainActivity, which shows the biometric prompt then re-runs it. */
    private fun requestBiometricThen(name: String, args: JSONObject) {
        pendingLockedAction = { runPhoneAction(name, args) }
        val intent = Intent(this, MainActivity::class.java).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            putExtra("vesper_biometric_reason", "to ${name.replace('_', ' ')}")
        }
        startActivity(intent)
    }

    private fun endConversation() {
        if (!inConversation) return
        inConversation = false
        gemini.disconnect()
        updateNotification("Vesper is standing by")
    }

    private fun scheduleReconnect() {
        if (!shouldKeepListening || reconnectJob?.isActive == true) return
        val delays = longArrayOf(1_500L, 3_000L, 6_000L, 12_000L, 30_000L)
        val waitMs = delays[reconnectAttempt.coerceAtMost(delays.lastIndex)]
        reconnectAttempt++
        updateNotification("Vesper reconnecting in ${waitMs / 1000}s")
        reconnectJob = scope.launch {
            delay(waitMs)
            if (shouldKeepListening && !inConversation) startConversation()
        }
    }

    private fun nowMs(): Long = System.currentTimeMillis()

    // ── Notification ────────────────────────────────────────────────────────────

    private fun createChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(CHANNEL_ID, "Vesper", NotificationManager.IMPORTANCE_LOW).apply {
                description = "Vesper background assistant status"
                setShowBadge(false)
            }
            (getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager)
                .createNotificationChannel(channel)
        }
    }

    private fun startAssistantForeground(text: String, includeLocation: Boolean = false) {
        val notification = buildNotification(text)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            var types = ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE
            if (includeLocation) types = types or ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION
            startForeground(NOTIF_ID, notification, types)
        } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val types = if (includeLocation) ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION else 0
            startForeground(NOTIF_ID, notification, types)
        } else {
            startForeground(NOTIF_ID, notification)
        }
    }

    private fun setForegroundLocationMode(enabled: Boolean): String? = try {
        startAssistantForeground(
            if (enabled) "Vesper is checking nearby places" else "Vesper is talking with you",
            includeLocation = enabled
        )
        null
    } catch (_: SecurityException) {
        "Android blocked background location. Grant precise location and 'Allow all the time' in app settings."
    }

    private fun buildNotification(text: String): Notification {
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val stop = PendingIntent.getService(
            this, 1, Intent(this, VesperService::class.java).apply { action = ACTION_STOP },
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle("Vesper")
            .setContentText(text)
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setContentIntent(open)
            .addAction(android.R.drawable.ic_menu_close_clear_cancel, "Stop", stop)
            .setOngoing(true)
            .setSilent(true)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .build()
    }

    private fun updateNotification(text: String) {
        (getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager)
            .notify(NOTIF_ID, buildNotification(text))
    }
}
