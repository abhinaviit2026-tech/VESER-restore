package com.hedremo.jarvisremote.call

import android.content.Context
import android.net.Uri
import android.provider.ContactsContract
import android.telecom.Call
import android.telecom.TelecomManager
import android.util.Log
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONObject

object VesperCallController {
    private const val TAG = "VesperCallController"

    val stateMachine = CallStateMachine()
    lateinit var autoAnswerPolicy: AutoAnswerPolicy
    
    var audioBridge: CallAudioBridge? = null
    var audioStreamer: CallAudioStreamer? = null
    var currentCall: Call? = null

    // ── Call AI Agent ────────────────────────────────────────────────────────
    private var appContext: Context? = null
    var callGeminiSession: CallGeminiSession? = null
        private set

    /** Hangup PendingIntent captured from the native dialer notification. */
    @Volatile var hangupPendingIntent: android.app.PendingIntent? = null

    /** Provide the API key for Gemini Live. Set by VesperService on init. */
    var apiKeyProvider: (suspend () -> String?)? = null

    /** Callback for VesperService to react to call AI events (pause/resume main session, etc.). */
    var onCallAIEvent: ((CallGeminiSession.Event) -> Unit)? = null

    fun placeCall(context: Context, number: String, contactName: String?, openingMessage: String? = null) {
        stateMachine.transition(CallState.OUTGOING_REQUESTED)
        hangupPendingIntent = null
        
        val callInfo = CallInfo(
            contactName = contactName,
            phoneNumber = number,
            direction = CallDirection.OUTGOING,
            openingMessage = openingMessage,
            startTime = System.currentTimeMillis()
        )
        stateMachine.setCallInfo(callInfo)

        val uri = Uri.fromParts("tel", number, null)
        try {
            // Launch call directly using system dialer (Google Phone, Samsung Phone, etc.)
            // Keeps the user's native phone app as the default dialer.
            val callIntent = android.content.Intent(android.content.Intent.ACTION_CALL, uri).apply {
                addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(callIntent)
            stateMachine.transition(CallState.DIALING, "Dialing via system dialer")
            Log.i(TAG, "Call placed via ACTION_CALL using native dialer to $number")
        } catch (e: SecurityException) {
            Log.e(TAG, "Missing CALL_PHONE permission", e)
            stateMachine.transition(CallState.FAILED, "Missing CALL_PHONE permission")
        } catch (e: Exception) {
            Log.w(TAG, "ACTION_CALL failed, attempting TelecomManager fallback", e)
            try {
                val telecomManager = context.getSystemService(Context.TELECOM_SERVICE) as TelecomManager
                telecomManager.placeCall(uri, null)
                stateMachine.transition(CallState.DIALING, "Dialing via TelecomManager")
            } catch (te: Exception) {
                Log.e(TAG, "TelecomManager call also failed", te)
                stateMachine.transition(CallState.FAILED, "Call failed: ${te.message}")
            }
        }
    }

    fun answerCall() {
        currentCall?.answer(android.telecom.VideoProfile.STATE_AUDIO_ONLY)
    }

    fun rejectCall() {
        currentCall?.reject(false, null)
    }

    fun endCall() {
        // 1. If InCallService is active (Vesper is default dialer)
        if (currentCall != null) {
            currentCall?.disconnect()
            return
        }

        // 2. If native dialer is used: trigger the captured notification action
        val pending = hangupPendingIntent
        if (pending != null) {
            try {
                pending.send()
                Log.i(TAG, "Hangup sent via native dialer notification PendingIntent")
                return
            } catch (e: Exception) {
                Log.w(TAG, "Failed to send hangup PendingIntent", e)
            }
        }

        // 3. Fallback: TelecomManager endCall (requires ANSWER_PHONE_CALLS permission)
        val ctx = appContext
        if (ctx != null) {
            try {
                val telecomManager = ctx.getSystemService(Context.TELECOM_SERVICE) as? TelecomManager
                @Suppress("DEPRECATION")
                telecomManager?.endCall()
                Log.i(TAG, "Call ended via TelecomManager.endCall()")
            } catch (e: Exception) {
                Log.w(TAG, "TelecomManager.endCall() fallback failed: ${e.message}")
            }
        }
    }

    fun holdCall() {
        currentCall?.hold()
    }

    fun resumeCall() {
        currentCall?.unhold()
    }

    /** Enable speakerphone via AudioManager when using system default dialer. */
    fun enableSpeakerphone(context: Context) {
        try {
            val audioManager = context.getSystemService(Context.AUDIO_SERVICE) as android.media.AudioManager
            audioManager.mode = android.media.AudioManager.MODE_IN_COMMUNICATION
            if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.S) {
                val speaker = audioManager.availableCommunicationDevices.firstOrNull {
                    it.type == android.media.AudioDeviceInfo.TYPE_BUILTIN_SPEAKER
                }
                if (speaker != null) {
                    audioManager.setCommunicationDevice(speaker)
                    Log.i(TAG, "Speakerphone enabled via setCommunicationDevice")
                }
            } else {
                @Suppress("DEPRECATION")
                audioManager.isSpeakerphoneOn = true
                Log.i(TAG, "Speakerphone enabled via isSpeakerphoneOn=true")
            }
        } catch (e: Exception) {
            Log.w(TAG, "Failed to enable speakerphone: ${e.message}")
        }
    }

    private val scope = CoroutineScope(Dispatchers.IO + SupervisorJob())
    private val httpClient = OkHttpClient.Builder()
        .connectTimeout(5, java.util.concurrent.TimeUnit.SECONDS)
        .build()

    fun init(context: Context) {
        appContext = context.applicationContext
        if (!::autoAnswerPolicy.isInitialized) {
            autoAnswerPolicy = AutoAnswerPolicy(context.applicationContext)
        }
        if (audioBridge == null) {
            audioBridge = AndroidNativeCallAudioBridge()
        }
        if (audioStreamer == null) {
            audioStreamer = CallAudioStreamer()
        }
    }

    private fun derivePcHost(): String {
        val serverAddr = com.hedremo.jarvisremote.network.NetworkManager.serverAddress.trim()
        val cleaned = serverAddr.removePrefix("http://").removePrefix("https://").removePrefix("ws://").removePrefix("wss://")
        val host = cleaned.substringBefore(":").trim()
        if (host.isNotBlank() && host != "192.168.1.100" && host != "127.0.0.1") {
            return host
        }
        return "10.224.209.38"
    }

    private fun sendBridgeControl(jsonObj: JSONObject) {
        val host = derivePcHost()
        val url = "ws://$host:8765"
        val request = Request.Builder().url(url).build()
        httpClient.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                webSocket.send(jsonObj.toString())
                webSocket.close(1000, "control sent")
            }
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                Log.w(TAG, "Bridge control notification failed: ${t.message}")
            }
        })
    }

    fun onCallConnected() {
        val ctx = appContext ?: return
        val keyProvider = apiKeyProvider

        // 1. Update state machine
        stateMachine.transition(CallState.CONNECTED, "Call is active")
        stateMachine.transition(CallState.AI_STARTING, "Starting AI call agent")

        // 2. Set speakerphone for acoustic bridge (caller's voice → speaker → mic → Gemini,
        //    Gemini's voice → speaker → mic → telephony uplink → caller)
        if (VesperInCallService.instance != null) {
            VesperInCallService.instance?.let { ics ->
                @Suppress("DEPRECATION")
                ics.setAudioRoute(android.telecom.CallAudioState.ROUTE_SPEAKER)
                Log.i(TAG, "Audio route set to SPEAKER via InCallService")
            }
        } else {
            enableSpeakerphone(ctx)
        }

        // 3. If no API key provider, fall back to legacy PC streaming
        if (keyProvider == null) {
            Log.w(TAG, "No API key provider — falling back to PC audio streaming")
            startLegacyPcStreaming()
            return
        }

        // 4. Create and start the dedicated Gemini Live call session
        val session = CallGeminiSession(ctx, keyProvider)
        session.onEvent = { event ->
            Log.d(TAG, "CallAI event: $event")
            when (event) {
                is CallGeminiSession.Event.Started -> {
                    stateMachine.transition(CallState.AI_ACTIVE, "AI conversation active")
                }
                is CallGeminiSession.Event.Speaking -> {
                    stateMachine.transition(CallState.AI_SPEAKING, "AI is speaking")
                }
                is CallGeminiSession.Event.Listening -> {
                    stateMachine.transition(CallState.CALLER_SPEAKING, "Listening to caller")
                }
                is CallGeminiSession.Event.HangupRequested -> {
                    Log.i(TAG, "AI requested hangup: ${event.reason}")
                    stateMachine.transition(CallState.DISCONNECTING, event.reason)
                    endCall()
                }
                is CallGeminiSession.Event.TransferRequested -> {
                    Log.i(TAG, "AI requested transfer: ${event.reason}")
                    // TODO: Vibrate/notify user to take over the call
                }
                is CallGeminiSession.Event.Error -> {
                    Log.e(TAG, "CallAI error: ${event.message}")
                }
                else -> {}
            }
            // Forward to VesperService for memory storage, session coordination, etc.
            onCallAIEvent?.invoke(event)
        }
        callGeminiSession = session

        val info = stateMachine.currentCallInfo ?: return
        scope.launch {
            session.start(info)
        }

        Log.i(TAG, "Call AI agent started for ${info.contactName ?: info.phoneNumber}")
    }

    fun onCallEnded() {
        // 1. Stop the AI call session
        callGeminiSession?.disconnect()
        callGeminiSession = null

        // 2. Also clean up legacy PC streaming resources (if they were used)
        audioBridge?.stopCapture()
        audioBridge?.stopPlayback()
        audioStreamer?.disconnect()

        // 3. Update state and notify
        stateMachine.transition(CallState.ENDED, "Call terminated")
        stateMachine.reset()

        // 4. Notify VesperService that the call ended (so it can resume its main Gemini session)
        onCallAIEvent?.invoke(CallGeminiSession.Event.Ended)

        Log.i(TAG, "Call ended — AI session and audio resources released")
    }

    /** Legacy fallback: stream call audio to the PC bridge (used when no API key is configured). */
    private fun startLegacyPcStreaming() {
        val bridge = audioBridge ?: return
        val streamer = audioStreamer ?: return
        val host = derivePcHost()
        val token = com.hedremo.jarvisremote.network.NetworkManager.authToken

        streamer.connect(host = host, port = 8770, token = token)
        bridge.startPlayback()
        bridge.startCapture { audioData -> streamer.sendAudio(audioData) }
        streamer.onRemoteAudio = { audioData -> bridge.writeAudio(audioData) }

        val info = stateMachine.currentCallInfo
        val payload = JSONObject().apply {
            put("type", "call_connected")
            put("contact", info?.contactName ?: "Unknown")
            put("number", info?.phoneNumber ?: "")
            put("direction", (info?.direction ?: CallDirection.OUTGOING).name.lowercase())
            info?.openingMessage?.let { put("opening_message", it) }
        }
        sendBridgeControl(payload)
        Log.i(TAG, "Legacy PC streaming started to $host:8770")
    }

    fun resolveContact(context: Context, nameOrNumber: String): Pair<String, String>? {
        val uri = Uri.withAppendedPath(ContactsContract.PhoneLookup.CONTENT_FILTER_URI, Uri.encode(nameOrNumber))
        val projection = arrayOf(ContactsContract.PhoneLookup.DISPLAY_NAME, ContactsContract.PhoneLookup.NUMBER)
        
        context.contentResolver.query(uri, projection, null, null, null)?.use { cursor ->
            if (cursor.moveToFirst()) {
                val name = cursor.getString(cursor.getColumnIndexOrThrow(ContactsContract.PhoneLookup.DISPLAY_NAME))
                val number = cursor.getString(cursor.getColumnIndexOrThrow(ContactsContract.PhoneLookup.NUMBER))
                return Pair(name, number)
            }
        }
        return null
    }
}
