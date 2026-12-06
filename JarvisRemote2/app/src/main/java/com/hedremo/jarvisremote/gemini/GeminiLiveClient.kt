package com.hedremo.jarvisremote.gemini

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioAttributes
import android.media.AudioDeviceInfo
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.os.Build
import android.os.SystemClock
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.AutomaticGainControl
import android.media.audiofx.NoiseSuppressor
import android.util.Base64
import android.util.Log
import androidx.annotation.RequiresPermission
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.SharedFlow
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicLong

/**
 * Manages a single Gemini Live bidirectional session: OkHttp WebSocket transport, mic capture
 * (AudioRecord, PCM16 16kHz mono in), and playback (AudioTrack, PCM16 24kHz mono out). Emits
 * a SharedFlow of events the caller reacts to. The API key is supplied per-connect and is never
 * logged.
 */
class GeminiLiveClient(
    private val context: Context,
    private val apiKeyProvider: suspend () -> String?
) {
    companion object {
        private const val PLAYBACK_IDLE_GRACE_MS = 650L
        private const val MAX_PLAYBACK_WRITE_MS = 45_000L

        /** Lightweight UI signal shared with the WebView home visualizer. */
        @Volatile var liveConnected: Boolean = false
            private set
        @Volatile var liveSpeaking: Boolean = false
            private set
    }
    private val TAG = "GeminiLive"

    sealed interface Event {
        object Opened : Event
        object Closed : Event
        data class Error(val message: String) : Event
        data class Transcript(val text: String, val fromUser: Boolean) : Event
        data class ToolCall(val name: String, val args: JSONObject, val callId: String) : Event
        object SpeakingStarted : Event
        object SpeakingFinished : Event
        object TurnComplete : Event
    }

    private val _events = MutableSharedFlow<Event>(extraBufferCapacity = 64)
    val events: SharedFlow<Event> = _events

    private val http = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .pingInterval(20, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .build()

    @Volatile private var webSocket: WebSocket? = null
    private val sessionGeneration = AtomicLong(0)
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    private var audioRecord: AudioRecord? = null
    private var micJob: Job? = null
    private var audioTrack: AudioTrack? = null
    private var speakingResetJob: Job? = null
    private val speakingStateLock = Any()
    private var playbackGeneration = 0L

    private var echoCanceler: AcousticEchoCanceler? = null
    private var noiseSuppressor: NoiseSuppressor? = null
    private var gainControl: AutomaticGainControl? = null
    private val audioManager by lazy { context.getSystemService(Context.AUDIO_SERVICE) as AudioManager }

    @Volatile private var connected = false
    // True while Vesper's own audio is playing — mic is muted then so it can't hear itself.
    @Volatile private var speaking = false
    @Volatile private var lastPlaybackAtElapsedMs = 0L

    suspend fun connect(systemInstruction: String, tools: JSONArray) {
        disconnect()
        val generation = sessionGeneration.incrementAndGet()
        val key = apiKeyProvider()
        if (key.isNullOrBlank()) {
            _events.tryEmit(Event.Error("No Gemini API key set. Add it in Settings."))
            return
        }
        val request = Request.Builder().url(GeminiConfig.endpoint(key)).build()
        val socket = http.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(ws: WebSocket, response: Response) {
                if (!isCurrentSession(generation)) {
                    ws.close(1000, "superseded")
                    return
                }
                connected = true
                liveConnected = true
                sendSetup(ws, systemInstruction, tools)
                startAudioPlayback(generation)
                if (!isCurrentSession(generation)) return
                _events.tryEmit(Event.Opened)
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
                connected = false
                liveConnected = false
                setSpeaking(false)
                _events.tryEmit(Event.Closed)
            }

            override fun onFailure(ws: WebSocket, t: Throwable, response: Response?) {
                if (!sessionGeneration.compareAndSet(generation, generation + 1)) return
                if (webSocket === ws) webSocket = null
                connected = false
                liveConnected = false
                setSpeaking(false)
                _events.tryEmit(Event.Error(t.message ?: "WebSocket failure"))
            }
        })
        if (isCurrentSession(generation)) {
            webSocket = socket
        } else {
            socket.close(1000, "superseded")
        }
    }

    private fun isCurrentSession(generation: Long): Boolean =
        sessionGeneration.get() == generation

    private fun sendSetup(ws: WebSocket, systemInstruction: String, tools: JSONArray) {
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
                    put("parts", JSONArray().put(JSONObject().put("text", systemInstruction)))
                })
                put("tools", tools)
            })
        }
        ws.send(setup.toString())
    }

    // ── Mic capture ────────────────────────────────────────────────────────────

    @SuppressLint("MissingPermission")
    @RequiresPermission(Manifest.permission.RECORD_AUDIO)
    fun startMic() {
        if (micJob != null) return
        val session = sessionGeneration.get()
        val minBuf = AudioRecord.getMinBufferSize(
            GeminiConfig.INPUT_SAMPLE_RATE,
            AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT
        ).coerceAtLeast(4096)

        val record = AudioRecord(
            MediaRecorder.AudioSource.VOICE_COMMUNICATION,
            GeminiConfig.INPUT_SAMPLE_RATE,
            AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
            minBuf
        )
        preferredInputDevice()?.let { record.setPreferredDevice(it) }
        audioRecord = record
        attachAudioEffects(record.audioSessionId)
        record.startRecording()

        micJob = scope.launch {
            val buffer = ByteArray(minBuf)
            while (isActive && connected && isCurrentSession(session)) {
                val read = record.read(buffer, 0, buffer.size)
                // Mute the mic while Vesper is talking (and for a short tail afterwards) so it can't
                // pick up its own voice from the speaker and start replying to itself.
                val muted = speaking ||
                    (SystemClock.elapsedRealtime() - lastPlaybackAtElapsedMs) < 300
                if (read > 0 && !muted && isCurrentSession(session)) {
                    sendAudioChunk(buffer.copyOf(read), session)
                }
            }
        }
    }

    /** Best-effort hardware/software echo cancellation, noise suppression, and gain control. */
    private fun attachAudioEffects(sessionId: Int) {
        runCatching {
            if (AcousticEchoCanceler.isAvailable())
                echoCanceler = AcousticEchoCanceler.create(sessionId)?.apply { enabled = true }
            if (NoiseSuppressor.isAvailable())
                noiseSuppressor = NoiseSuppressor.create(sessionId)?.apply { enabled = true }
            if (AutomaticGainControl.isAvailable())
                gainControl = AutomaticGainControl.create(sessionId)?.apply { enabled = true }
        }
    }

    fun stopMic() {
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
                    put("mimeType", "audio/pcm;rate=${GeminiConfig.INPUT_SAMPLE_RATE}")
                })
            })
        }
        ws.send(msg.toString())
    }

    fun sendText(text: String) {
        val ws = webSocket ?: return
        val msg = JSONObject().apply {
            put("clientContent", JSONObject().apply {
                put("turns", JSONArray().put(JSONObject().apply {
                    put("role", "user")
                    put("parts", JSONArray().put(JSONObject().put("text", text)))
                }))
                put("turnComplete", true)
            })
        }
        ws.send(msg.toString())
    }

    fun sendToolResponse(callId: String, name: String, result: JSONObject) {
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

    // ── Server message handling ────────────────────────────────────────────────

    private fun handleServerMessage(text: String, generation: Long) {
        if (!isCurrentSession(generation)) return
        try {
            val root = JSONObject(text)

            root.optJSONObject("serverContent")?.let { sc ->
                sc.optJSONObject("modelTurn")?.optJSONArray("parts")?.let { parts ->
                    for (i in 0 until parts.length()) {
                        val part = parts.getJSONObject(i)
                        part.optJSONObject("inlineData")?.let { inline ->
                            val data = inline.optString("data")
                            if (data.isNotEmpty()) {
                                playAudio(Base64.decode(data, Base64.NO_WRAP), generation)
                            }
                        }
                        part.optString("text").takeIf { it.isNotEmpty() }?.let {
                            if (isCurrentSession(generation)) {
                                _events.tryEmit(Event.Transcript(it, fromUser = false))
                            }
                        }
                    }
                }
                // interrupted = user barged in; stop speaking immediately.
                if (!isCurrentSession(generation)) return
                if (sc.optBoolean("interrupted")) interruptPlayback()
                if (sc.optBoolean("turnComplete")) {
                    _events.tryEmit(Event.TurnComplete)
                }
            }

            root.optJSONObject("toolCall")?.optJSONArray("functionCalls")?.let { calls ->
                for (i in 0 until calls.length()) {
                    if (!isCurrentSession(generation)) return
                    val call = calls.getJSONObject(i)
                    _events.tryEmit(
                        Event.ToolCall(
                            name = call.optString("name"),
                            args = call.optJSONObject("args") ?: JSONObject(),
                            callId = call.optString("id")
                        )
                    )
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "Parse error: ${e.message}")
        }
    }

    // ── Playback ───────────────────────────────────────────────────────────────

    private fun startAudioPlayback(generation: Long) {
        if (!isCurrentSession(generation)) return
        if (audioTrack != null) return
        routeCommunicationAudio()
        val minBuf = AudioTrack.getMinBufferSize(
            GeminiConfig.OUTPUT_SAMPLE_RATE,
            AudioFormat.CHANNEL_OUT_MONO,
            AudioFormat.ENCODING_PCM_16BIT
        ).coerceAtLeast(8192)

        val track = AudioTrack.Builder()
            .setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_ASSISTANT)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                    .build()
            )
            .setAudioFormat(
                AudioFormat.Builder()
                    .setSampleRate(GeminiConfig.OUTPUT_SAMPLE_RATE)
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                    .build()
            )
            .setBufferSizeInBytes(minBuf)
            .setTransferMode(AudioTrack.MODE_STREAM)
            .build()
            .also { track ->
                preferredOutputDevice()?.let { device -> track.setPreferredDevice(device) }
                track.play()
            }
        if (isCurrentSession(generation)) {
            audioTrack = track
        } else {
            runCatching { track.stop() }
            track.release()
        }
    }

    /** Prefer a connected earbud/headset while retaining the phone mic/speaker as fallback. */
    private fun routeCommunicationAudio() {
        runCatching {
            audioManager.mode = AudioManager.MODE_IN_COMMUNICATION
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                val preferred = audioManager.availableCommunicationDevices.firstOrNull { isHeadset(it) }
                if (preferred != null) audioManager.setCommunicationDevice(preferred)
            }
        }
    }

    private fun preferredInputDevice(): AudioDeviceInfo? = runCatching {
        audioManager.getDevices(AudioManager.GET_DEVICES_INPUTS).firstOrNull { isHeadset(it) }
    }.getOrNull()

    private fun preferredOutputDevice(): AudioDeviceInfo? = runCatching {
        audioManager.getDevices(AudioManager.GET_DEVICES_OUTPUTS).firstOrNull { isHeadset(it) }
    }.getOrNull()

    private fun isHeadset(device: AudioDeviceInfo): Boolean = device.type in setOf(
        AudioDeviceInfo.TYPE_BLUETOOTH_SCO,
        AudioDeviceInfo.TYPE_BLE_HEADSET,
        AudioDeviceInfo.TYPE_WIRED_HEADSET,
        AudioDeviceInfo.TYPE_WIRED_HEADPHONES,
        AudioDeviceInfo.TYPE_USB_HEADSET
    )

    private fun playAudio(pcm16: ByteArray, session: Long) {
        if (!isCurrentSession(session)) return
        lastPlaybackAtElapsedMs = SystemClock.elapsedRealtime()
        val playback = markSpeaking()
        scheduleSpeakingReset(MAX_PLAYBACK_WRITE_MS, playback)
        val written = runCatching {
            audioTrack?.write(pcm16, 0, pcm16.size) ?: 0
        }.onFailure {
            Log.w(TAG, "Audio playback failed: ${it.javaClass.simpleName}")
        }.getOrDefault(0)
        if (!isCurrentSession(session)) return
        if (written <= 0) {
            setSpeaking(false)
            return
        }
        lastPlaybackAtElapsedMs = SystemClock.elapsedRealtime()
        // The byte-array overload is blocking: when it returns, only the AudioTrack buffer tail
        // remains. Re-applying the full PCM duration here makes the UI appear stuck after speech.
        scheduleSpeakingReset(PLAYBACK_IDLE_GRACE_MS, playback)
    }

    /**
     * Gemini normally sends turnComplete, but a dropped final control packet must not leave the
     * UI in SPEAKING or keep the microphone muted forever. Reset after the final queued PCM chunk.
     */
    private fun scheduleSpeakingReset(delayMs: Long, playback: Long) {
        val resetJob = scope.launch {
            delay(delayMs)
            completeSpeakingIfCurrent(playback)
        }
        val shouldCancel = synchronized(speakingStateLock) {
            if (playbackGeneration != playback) {
                true
            } else {
                speakingResetJob?.cancel()
                speakingResetJob = resetJob
                false
            }
        }
        if (shouldCancel) resetJob.cancel()
    }

    private fun setSpeaking(active: Boolean) {
        if (active) {
            markSpeaking()
            return
        }
        var resetJob: Job? = null
        val changed = synchronized(speakingStateLock) {
            playbackGeneration++
            resetJob = speakingResetJob
            speakingResetJob = null
            val wasChanged = speaking || liveSpeaking
            speaking = false
            liveSpeaking = false
            wasChanged
        }
        resetJob?.cancel()
        if (changed) {
            _events.tryEmit(Event.SpeakingFinished)
        }
    }

    private fun markSpeaking(): Long {
        var resetJob: Job? = null
        var changed = false
        val playback = synchronized(speakingStateLock) {
            playbackGeneration++
            resetJob = speakingResetJob
            speakingResetJob = null
            changed = !speaking || !liveSpeaking
            speaking = true
            liveSpeaking = true
            playbackGeneration
        }
        resetJob?.cancel()
        if (changed) _events.tryEmit(Event.SpeakingStarted)
        return playback
    }

    private fun completeSpeakingIfCurrent(playback: Long) {
        var changed = false
        synchronized(speakingStateLock) {
            if (playbackGeneration != playback) return
            playbackGeneration++
            speakingResetJob = null
            changed = speaking || liveSpeaking
            speaking = false
            liveSpeaking = false
        }
        if (changed) _events.tryEmit(Event.SpeakingFinished)
    }

    private fun interruptPlayback() {
        runCatching {
            audioTrack?.let { track ->
                track.pause()
                track.flush()
                track.play()
            }
        }
        setSpeaking(false)
    }

    // ── Teardown ───────────────────────────────────────────────────────────────

    fun disconnect() {
        sessionGeneration.incrementAndGet()
        val socket = webSocket
        webSocket = null
        connected = false
        liveConnected = false
        setSpeaking(false)
        stopMic()
        audioTrack?.apply { runCatching { stop() }; release() }
        audioTrack = null
        runCatching {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) audioManager.clearCommunicationDevice()
            audioManager.mode = AudioManager.MODE_NORMAL
        }
        socket?.close(1000, "client done")
    }

    val isConnected: Boolean get() = connected
}
