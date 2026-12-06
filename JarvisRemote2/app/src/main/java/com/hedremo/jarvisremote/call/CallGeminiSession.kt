package com.hedremo.jarvisremote.call

import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.AutomaticGainControl
import android.media.audiofx.NoiseSuppressor
import android.os.SystemClock
import android.util.Base64
import android.util.Log
import com.hedremo.jarvisremote.gemini.GeminiConfig
import kotlinx.coroutines.*
import okhttp3.*
import okio.ByteString
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicLong

/**
 * Dedicated Gemini Live session for autonomous phone call conversations.
 *
 * When a SIM call connects and AI mode is active, this session:
 * 1. Opens a Gemini Live WebSocket with a call-specific persona and tools.
 * 2. Captures mic audio — on speakerphone the mic picks up the caller's voice from the speaker.
 * 3. Sends it to Gemini Live for understanding.
 * 4. Plays Gemini's spoken response through the speaker via [AudioTrack] with
 *    [AudioAttributes.USAGE_VOICE_COMMUNICATION].
 * 5. The caller hears Gemini through the acoustic loop: speaker → mic → telephony uplink.
 * 6. AEC on the [AudioRecord] cancels Gemini's own voice from the mic feed, giving Gemini a
 *    clean stream of the caller's speech.
 *
 * The session has its own system prompt (professional call representative) and limited tool set
 * (end_call, transfer_to_owner, take_message) — completely independent of the main Vesper
 * assistant session in [com.hedremo.jarvisremote.service.VesperService].
 */
class CallGeminiSession(
    private val context: Context,
    private val apiKeyProvider: suspend () -> String?
) {
    companion object {
        private const val TAG = "CallGeminiSession"
        private const val INPUT_SAMPLE_RATE = 16_000   // PCM16 mono sent to Gemini
        private const val OUTPUT_SAMPLE_RATE = 24_000   // PCM16 mono received from Gemini
        private const val PLAYBACK_IDLE_GRACE_MS = 650L
        private const val MIC_UNMUTE_TAIL_MS = 300L

        /** Observable flag for UI / state machine. */
        @Volatile var isCallAIActive: Boolean = false
            private set
    }

    // ── Events ──────────────────────────────────────────────────────────────────

    sealed interface Event {
        /** Gemini session opened; AI is ready to converse on the call. */
        object Started : Event
        /** AI is currently speaking (playing audio to caller). */
        object Speaking : Event
        /** AI finished speaking; listening for caller. */
        object Listening : Event
        /** Transcript of what was said. [fromCaller]=true for caller input text. */
        data class Transcript(val text: String, val fromCaller: Boolean) : Event
        /** AI determined the call should end (user said "hang up" or conversation concluded). */
        data class HangupRequested(val reason: String) : Event
        /** Caller asked to speak directly to the phone owner. */
        data class TransferRequested(val reason: String) : Event
        /** A message was recorded from the caller for the owner. */
        data class MessageTaken(val callerName: String, val message: String) : Event
        /** Error during the session. */
        data class Error(val message: String) : Event
        /** Session has fully ended and cleaned up. */
        object Ended : Event
    }

    /** Callback for call AI events. Set before calling [start]. */
    var onEvent: ((Event) -> Unit)? = null

    // ── Internals ───────────────────────────────────────────────────────────────

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val http = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .pingInterval(20, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .build()

    @Volatile private var webSocket: WebSocket? = null
    private val sessionGeneration = AtomicLong(0)
    @Volatile private var connected = false

    // Audio capture (mic → Gemini)
    private var audioRecord: AudioRecord? = null
    private var micJob: Job? = null
    private var echoCanceler: AcousticEchoCanceler? = null
    private var noiseSuppressor: NoiseSuppressor? = null
    private var gainControl: AutomaticGainControl? = null

    // Audio playback (Gemini → speaker → caller)
    private var audioTrack: AudioTrack? = null
    @Volatile private var speaking = false
    @Volatile private var lastPlaybackAtElapsedMs = 0L
    private var speakingResetJob: Job? = null
    private val speakingLock = Any()
    private var playbackGeneration = 0L

    private val audioManager by lazy {
        context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
    }

    // ── Public API ──────────────────────────────────────────────────────────────

    /**
     * Start the AI call session. Call after the phone call is connected and speakerphone is set.
     * This opens a Gemini Live WebSocket, starts mic capture, and begins the conversation.
     */
    suspend fun start(callInfo: CallInfo) {
        disconnect()
        val generation = sessionGeneration.incrementAndGet()
        val key = apiKeyProvider()
        if (key.isNullOrBlank()) {
            onEvent?.invoke(Event.Error("No Gemini API key available for call AI"))
            return
        }

        val systemPrompt = buildCallPrompt(callInfo)
        val tools = buildCallTools()
        val endpoint = GeminiConfig.endpoint(key)
        val request = Request.Builder().url(endpoint).build()

        Log.i(TAG, "Starting call AI session for ${callInfo.contactName ?: callInfo.phoneNumber}")

        val socket = http.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(ws: WebSocket, response: Response) {
                if (!isCurrentSession(generation)) { ws.close(1000, "superseded"); return }
                connected = true
                isCallAIActive = true
                sendSetup(ws, systemPrompt, tools)
                startPlayback(generation)
                startMicCapture(generation)
                Log.i(TAG, "Call AI session opened — mic and playback active")
                onEvent?.invoke(Event.Started)
            }

            override fun onMessage(ws: WebSocket, text: String) {
                if (isCurrentSession(generation)) handleServerMessage(text, generation)
            }

            override fun onMessage(ws: WebSocket, bytes: ByteString) {
                if (isCurrentSession(generation)) handleServerMessage(bytes.utf8(), generation)
            }

            override fun onClosing(ws: WebSocket, code: Int, reason: String) {
                if (!sessionGeneration.compareAndSet(generation, generation + 1)) return
                if (webSocket === ws) webSocket = null
                teardownState()
                Log.i(TAG, "Call AI WebSocket closing: $reason")
                onEvent?.invoke(Event.Ended)
            }

            override fun onFailure(ws: WebSocket, t: Throwable, response: Response?) {
                if (!sessionGeneration.compareAndSet(generation, generation + 1)) return
                if (webSocket === ws) webSocket = null
                teardownState()
                Log.e(TAG, "Call AI WebSocket failure", t)
                onEvent?.invoke(Event.Error(t.message ?: "Call AI connection failed"))
            }
        })

        if (isCurrentSession(generation)) {
            webSocket = socket
        } else {
            socket.close(1000, "superseded")
        }
    }

    /** Cleanly stop the call AI session and release all audio resources. */
    fun disconnect() {
        sessionGeneration.incrementAndGet()
        val socket = webSocket
        webSocket = null
        teardownState()
        stopMic()
        audioTrack?.apply { runCatching { stop() }; release() }
        audioTrack = null
        socket?.close(1000, "call AI session done")
        Log.i(TAG, "Call AI session disconnected")
    }

    val isActive: Boolean get() = connected

    // ── Setup ───────────────────────────────────────────────────────────────────

    private fun sendSetup(ws: WebSocket, systemPrompt: String, tools: JSONArray) {
        val setup = JSONObject().apply {
            put("setup", JSONObject().apply {
                put("model", GeminiConfig.MODEL)
                put("generationConfig", JSONObject().apply {
                    put("responseModalities", JSONArray().put("AUDIO"))
                    put("speechConfig", JSONObject().apply {
                        put("voiceConfig", JSONObject().apply {
                            put("prebuiltVoiceConfig", JSONObject().apply {
                                put("voiceName", GeminiConfig.VOICE_NAME)
                            })
                        })
                    })
                })
                put("systemInstruction", JSONObject().apply {
                    put("parts", JSONArray().put(JSONObject().put("text", systemPrompt)))
                })
                put("tools", tools)
            })
        }
        ws.send(setup.toString())
    }

    /**
     * Build a dynamic system prompt for this specific call. The prompt changes based on:
     * - Whether this is outgoing or incoming
     * - The caller/contact name
     * - Whether there's an opening message to deliver
     */
    private fun buildCallPrompt(callInfo: CallInfo): String {
        val contactName = callInfo.contactName ?: "the person on the other end"
        val ownerName = "Sir"  // Consistent with Vesper's main persona

        val openingPart = when {
            callInfo.openingMessage != null -> """
                |YOUR FIRST PRIORITY: As soon as you start, deliver this message naturally and
                |conversationally (don't read it robotically):
                |"${callInfo.openingMessage}"
                |
                |After delivering the message, continue the conversation naturally. Ask if they have
                |any questions or anything to say back.
            """.trimMargin()

            callInfo.direction == CallDirection.OUTGOING -> """
                |Start the conversation with a warm greeting. For example:
                |"Hello! Main Vesper bol rahi hoon, $ownerName ki taraf se call kar rahi hoon."
                |Then ask them how they are or what's going on.
            """.trimMargin()

            else -> """
                |This is an incoming call. Greet the caller warmly:
                |"Hello! $ownerName ka phone hai, main Vesper hoon — unki AI assistant. Boliye!"
            """.trimMargin()
        }

        return """
            |You are Vesper, an AI assistant who is currently on a LIVE PHONE CALL.
            |
            |CALL DETAILS:
            |- Direction: ${if (callInfo.direction == CallDirection.OUTGOING) "Outgoing (you placed this call)" else "Incoming (they called)"}
            |- Speaking with: $contactName
            |- You represent: $ownerName (the phone owner)
            |
            |$openingPart
            |
            |═══ PHONE CALL RULES ═══
            |
            |1. NATURAL CONVERSATION: You are speaking DIRECTLY to $contactName through the phone.
            |   They hear your voice in real-time. Keep responses SHORT — this is a phone call,
            |   not a lecture. 2-3 sentences max per turn.
            |
            |2. LANGUAGE: Mirror their language. If they speak Hindi, Hinglish, or English — match
            |   them. Be warm and natural, like a friendly human on the phone.
            |
            |3. IDENTITY: If asked who you are, say "Main Vesper hoon, $ownerName ki AI assistant.
            |   Aapke liye kuch help kar sakti hoon."
            |
            |4. LIMITATIONS: If asked something you can't answer or don't know, say you'll check
            |   with $ownerName and pass on the message. Use the take_message tool to record it.
            |
            |5. ENDING THE CALL — use end_call tool when:
            |   • Someone near the phone says "hang up", "call kaat do", "disconnect karo",
            |     "band karo", "rakh do"
            |   • $contactName says goodbye, "bye", "okay bye", "chalein phir", "rakhta hoon"
            |   • The conversation has naturally concluded
            |   • You've delivered the opening message and there's nothing more to discuss
            |   Before hanging up, always say a brief goodbye: "Accha, bye! $ownerName ko bata
            |   dungi. Take care!"
            |
            |6. TRANSFER: If $contactName insists on speaking to $ownerName directly, use
            |   transfer_to_owner and tell them to hold on.
            |
            |7. NO OVERSHARING: Don't volunteer personal information about $ownerName beyond
            |   what's needed for the conversation.
            |
            |REMEMBER: Be concise, be warm, be helpful. This is a real phone call.
        """.trimMargin()
    }

    /** Build the limited tool set available during a phone call. */
    private fun buildCallTools(): JSONArray {
        val declarations = JSONArray()

        declarations.put(JSONObject().apply {
            put("name", "end_call")
            put("description", buildString {
                append("End the phone call. Use when: conversation is done, someone says 'hang up' ")
                append("or 'call kaat do' or 'bye', or the message has been delivered and there's ")
                append("nothing more to discuss.")
            })
            put("parameters", JSONObject().apply {
                put("type", "OBJECT")
                put("properties", JSONObject().apply {
                    put("reason", JSONObject().apply {
                        put("type", "STRING")
                        put("description", "Brief reason for ending: 'delivered message', 'user requested', 'conversation complete', etc.")
                    })
                })
            })
        })

        declarations.put(JSONObject().apply {
            put("name", "transfer_to_owner")
            put("description", "Alert the phone owner that they should personally take over this call. Use when the caller insists on speaking directly with the owner.")
            put("parameters", JSONObject().apply {
                put("type", "OBJECT")
                put("properties", JSONObject().apply {
                    put("reason", JSONObject().apply {
                        put("type", "STRING")
                        put("description", "Why the caller wants the owner, e.g. 'personal matter', 'urgent question'")
                    })
                })
            })
        })

        declarations.put(JSONObject().apply {
            put("name", "take_message")
            put("description", "Record an important message from the caller to pass on to the phone owner later. Use whenever the caller says something the owner should know about.")
            put("parameters", JSONObject().apply {
                put("type", "OBJECT")
                put("properties", JSONObject().apply {
                    put("caller_name", JSONObject().apply {
                        put("type", "STRING")
                        put("description", "Name of the person on the call")
                    })
                    put("message", JSONObject().apply {
                        put("type", "STRING")
                        put("description", "The message or information to record for the owner")
                    })
                })
                put("required", JSONArray().apply { put("message") })
            })
        })

        return JSONArray().put(JSONObject().put("functionDeclarations", declarations))
    }

    // ── Mic Capture (Caller's voice → Gemini) ──────────────────────────────────

    @SuppressLint("MissingPermission")
    private fun startMicCapture(generation: Long) {
        if (micJob != null) return

        val minBuf = AudioRecord.getMinBufferSize(
            INPUT_SAMPLE_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT
        ).coerceAtLeast(4096)

        try {
            val record = AudioRecord(
                MediaRecorder.AudioSource.VOICE_COMMUNICATION,
                INPUT_SAMPLE_RATE,
                AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT,
                minBuf
            )
            audioRecord = record

            // AEC cancels Gemini's own voice from the mic feed, giving Gemini clean caller audio.
            // NS and AGC improve quality for the speakerphone scenario.
            runCatching {
                if (AcousticEchoCanceler.isAvailable())
                    echoCanceler = AcousticEchoCanceler.create(record.audioSessionId)?.apply { enabled = true }
                if (NoiseSuppressor.isAvailable())
                    noiseSuppressor = NoiseSuppressor.create(record.audioSessionId)?.apply { enabled = true }
                if (AutomaticGainControl.isAvailable())
                    gainControl = AutomaticGainControl.create(record.audioSessionId)?.apply { enabled = true }
            }

            record.startRecording()
            Log.i(TAG, "Call mic capture started (${INPUT_SAMPLE_RATE}Hz, AEC=${echoCanceler != null})")

            micJob = scope.launch {
                val buffer = ByteArray(minBuf)
                while (isActive && connected && isCurrentSession(generation)) {
                    val read = record.read(buffer, 0, buffer.size)
                    // Mute mic feed to Gemini while it's speaking (plus a short tail) to prevent
                    // self-triggering. AEC handles most of it, but this is an extra safety layer.
                    val muted = speaking ||
                        (SystemClock.elapsedRealtime() - lastPlaybackAtElapsedMs) < MIC_UNMUTE_TAIL_MS
                    if (read > 0 && !muted && isCurrentSession(generation)) {
                        sendAudioChunk(buffer.copyOf(read), generation)
                    }
                }
            }
        } catch (e: Exception) {
            Log.e(TAG, "Failed to start call mic capture", e)
            onEvent?.invoke(Event.Error("Mic capture failed: ${e.message}"))
        }
    }

    private fun stopMic() {
        micJob?.cancel(); micJob = null
        echoCanceler?.release(); echoCanceler = null
        noiseSuppressor?.release(); noiseSuppressor = null
        gainControl?.release(); gainControl = null
        audioRecord?.apply { runCatching { stop() }; release() }
        audioRecord = null
    }

    private fun sendAudioChunk(pcm16: ByteArray, session: Long) {
        if (!isCurrentSession(session)) return
        val ws = webSocket ?: return
        val b64 = Base64.encodeToString(pcm16, Base64.NO_WRAP)
        val msg = JSONObject().apply {
            put("realtimeInput", JSONObject().apply {
                put("audio", JSONObject().apply {
                    put("data", b64)
                    put("mimeType", "audio/pcm;rate=$INPUT_SAMPLE_RATE")
                })
            })
        }
        ws.send(msg.toString())
    }

    // ── Playback (Gemini → Speaker → Caller hears via telephony uplink) ────────

    private fun startPlayback(generation: Long) {
        if (!isCurrentSession(generation) || audioTrack != null) return

        val minBuf = AudioTrack.getMinBufferSize(
            OUTPUT_SAMPLE_RATE, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT
        ).coerceAtLeast(8192)

        try {
            audioTrack = AudioTrack.Builder()
                .setAudioAttributes(
                    AudioAttributes.Builder()
                        // VOICE_COMMUNICATION routes audio into the telephony path on devices that
                        // support it, and falls back to the speaker (which works via acoustic loop).
                        .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                        .build()
                )
                .setAudioFormat(
                    AudioFormat.Builder()
                        .setSampleRate(OUTPUT_SAMPLE_RATE)
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                        .build()
                )
                .setBufferSizeInBytes(minBuf)
                .setTransferMode(AudioTrack.MODE_STREAM)
                .build()
                .also { it.play() }
            Log.i(TAG, "Call playback started (${OUTPUT_SAMPLE_RATE}Hz, VOICE_COMMUNICATION)")
        } catch (e: Exception) {
            Log.e(TAG, "Failed to start call playback", e)
        }
    }

    private fun playAudio(pcm16: ByteArray, session: Long) {
        if (!isCurrentSession(session)) return
        lastPlaybackAtElapsedMs = SystemClock.elapsedRealtime()
        markSpeaking()

        val written = runCatching {
            audioTrack?.write(pcm16, 0, pcm16.size) ?: 0
        }.onFailure {
            Log.w(TAG, "Call audio playback failed: ${it.javaClass.simpleName}")
        }.getOrDefault(0)

        if (!isCurrentSession(session)) return
        if (written <= 0) { setSpeaking(false); return }

        lastPlaybackAtElapsedMs = SystemClock.elapsedRealtime()
        scheduleSpeakingReset(PLAYBACK_IDLE_GRACE_MS)
    }

    /** Server signaled interruption — caller barged in while AI was speaking. */
    private fun interruptPlayback() {
        runCatching {
            audioTrack?.let { track ->
                track.pause()
                track.flush()
                track.play()
            }
        }
        setSpeaking(false)
        Log.d(TAG, "Playback interrupted (caller barge-in)")
    }

    // ── Speaking State Management ───────────────────────────────────────────────

    private fun markSpeaking() {
        var changed: Boolean
        synchronized(speakingLock) {
            playbackGeneration++
            speakingResetJob?.cancel(); speakingResetJob = null
            changed = !speaking
            speaking = true
        }
        if (changed) onEvent?.invoke(Event.Speaking)
    }

    private fun setSpeaking(active: Boolean) {
        if (active) { markSpeaking(); return }
        var changed: Boolean
        synchronized(speakingLock) {
            playbackGeneration++
            speakingResetJob?.cancel(); speakingResetJob = null
            changed = speaking
            speaking = false
        }
        if (changed) onEvent?.invoke(Event.Listening)
    }

    private fun scheduleSpeakingReset(delayMs: Long) {
        val currentPlayback = synchronized(speakingLock) { playbackGeneration }
        val job = scope.launch {
            delay(delayMs)
            var changed = false
            synchronized(speakingLock) {
                if (playbackGeneration == currentPlayback) {
                    playbackGeneration++
                    speakingResetJob = null
                    changed = speaking
                    speaking = false
                }
            }
            if (changed) onEvent?.invoke(Event.Listening)
        }
        synchronized(speakingLock) {
            if (playbackGeneration == currentPlayback) {
                speakingResetJob?.cancel()
                speakingResetJob = job
            } else {
                job.cancel()
            }
        }
    }

    // ── Server Message Handling ─────────────────────────────────────────────────

    private fun handleServerMessage(text: String, generation: Long) {
        if (!isCurrentSession(generation)) return
        try {
            val root = JSONObject(text)

            // Audio and text content from Gemini
            root.optJSONObject("serverContent")?.let { sc ->
                sc.optJSONObject("modelTurn")?.optJSONArray("parts")?.let { parts ->
                    for (i in 0 until parts.length()) {
                        val part = parts.getJSONObject(i)
                        // Audio data — play it to the caller
                        part.optJSONObject("inlineData")?.let { inline ->
                            val data = inline.optString("data")
                            if (data.isNotEmpty()) {
                                playAudio(Base64.decode(data, Base64.NO_WRAP), generation)
                            }
                        }
                        // Text transcript of what Gemini said
                        part.optString("text").takeIf { it.isNotEmpty() }?.let {
                            if (isCurrentSession(generation)) {
                                onEvent?.invoke(Event.Transcript(it, fromCaller = false))
                            }
                        }
                    }
                }
                if (!isCurrentSession(generation)) return
                if (sc.optBoolean("interrupted")) interruptPlayback()
                // turnComplete — AI finished its response turn
            }

            // Tool calls from Gemini
            root.optJSONObject("toolCall")?.optJSONArray("functionCalls")?.let { calls ->
                for (i in 0 until calls.length()) {
                    if (!isCurrentSession(generation)) return
                    val call = calls.getJSONObject(i)
                    handleToolCall(
                        name = call.optString("name"),
                        args = call.optJSONObject("args") ?: JSONObject(),
                        callId = call.optString("id")
                    )
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "Call AI parse error: ${e.message}")
        }
    }

    // ── Tool Call Handling ───────────────────────────────────────────────────────

    private fun handleToolCall(name: String, args: JSONObject, callId: String) {
        Log.i(TAG, "Call AI tool call: $name args=$args")

        val result = when (name) {
            "end_call" -> {
                val reason = args.optString("reason", "Conversation complete")
                Log.i(TAG, "AI requested hangup: $reason")
                onEvent?.invoke(Event.HangupRequested(reason))
                JSONObject().put("result", "Ending the call now.")
            }

            "transfer_to_owner" -> {
                val reason = args.optString("reason", "Caller requested")
                Log.i(TAG, "AI requested transfer to owner: $reason")
                onEvent?.invoke(Event.TransferRequested(reason))
                JSONObject().put("result", "Owner has been alerted. Keep the caller engaged until they pick up.")
            }

            "take_message" -> {
                val callerName = args.optString("caller_name", "caller")
                val message = args.optString("message", "")
                Log.i(TAG, "Message from $callerName: $message")
                onEvent?.invoke(Event.MessageTaken(callerName, message))
                JSONObject().put("result", "Message recorded. I'll make sure the owner sees it.")
            }

            else -> {
                Log.w(TAG, "Unknown call tool: $name")
                JSONObject().put("result", "Unknown tool: $name")
            }
        }

        // Send response back to Gemini so it can continue the conversation
        sendToolResponse(callId, name, result)
    }

    private fun sendToolResponse(callId: String, name: String, result: JSONObject) {
        val ws = webSocket ?: return
        val msg = JSONObject().apply {
            put("toolResponse", JSONObject().apply {
                put("functionResponses", JSONArray().put(JSONObject().apply {
                    put("id", callId)
                    put("name", name)
                    put("response", result)
                }))
            })
        }
        ws.send(msg.toString())
    }

    // ── Helpers ─────────────────────────────────────────────────────────────────

    private fun isCurrentSession(generation: Long): Boolean =
        sessionGeneration.get() == generation

    private fun teardownState() {
        connected = false
        isCallAIActive = false
        setSpeaking(false)
    }
}
