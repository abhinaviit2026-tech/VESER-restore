package com.hedremo.jarvisremote.network

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okhttp3.Response
import okio.ByteString
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit
import java.nio.ByteBuffer
import java.nio.ByteOrder

/**
 * StreamManager talks to stream_server.py (port 8766).
 * Separate from NetworkManager (JARVIS commands, port 5000)
 *
 * Protocol v3 ACKs a displayed frame by sequence to keep the newest screen visible.
 */
object StreamManager {
    var authToken: String = ""

    /**
     * Single address field shared with NetworkManager (e.g. "192.168.1.100:5000").
     * Stream server runs on port 8766; we derive it automatically
     * from the same host so the user only enters ONE address.
     */
    var streamAddress: String = "192.168.1.100:5000"

    private fun deriveStreamHost(): String {
        var addr = streamAddress.trim().trimEnd('/')
        addr = addr.removePrefix("http://").removePrefix("https://").removePrefix("ws://").removePrefix("wss://")
        // strip any existing port, keep host/IP only
        val host = addr.substringBefore(":")
        return host
    }

    val streamBaseUrl: String
        get() = "http://${deriveStreamHost()}:8766"

    private val wsBaseUrl: String
        get() = streamBaseUrl.replaceFirst("http", "ws")

    private val client = OkHttpClient.Builder()
        .addInterceptor { chain ->
            chain.proceed(chain.request().newBuilder().header("X-Jarvis-Token", authToken).build())
        }
        .connectTimeout(5, TimeUnit.SECONDS)
        .readTimeout(10, TimeUnit.SECONDS)
        .writeTimeout(5, TimeUnit.SECONDS)
        .build()

    // ── Ping ──────────────────────────────────────────────────────────────────

    suspend fun ping(): Boolean = withContext(Dispatchers.IO) {
        try {
            client.newCall(Request.Builder().url("$streamBaseUrl/ping").get().build())
                .execute().isSuccessful
        } catch (e: Exception) { false }
    }

    // ── WebSocket low-latency stream ─────────────────────────────────────────

    interface FrameListener {
        fun onFrame(jpeg: ByteArray, acknowledge: () -> Unit)
        fun onStateChange(connected: Boolean)
    }

    private var activeSocket: WebSocket? = null
    private var socketGeneration = 0

    /** Opens the binary JPEG WebSocket. Call [closeWebSocket] to stop. */
    fun openWebSocket(listener: FrameListener) {
        closeWebSocket()
        val generation = socketGeneration
        val request = Request.Builder().url("$wsBaseUrl/stream/ws?protocol=3&max_inflight=1").build()
        activeSocket = client.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                if (generation == socketGeneration) listener.onStateChange(true)
            }

            override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                if (generation != socketGeneration) return
                val payload = bytes.toByteArray()
                if (payload.size < 29) return
                val header = ByteBuffer.wrap(payload).order(ByteOrder.BIG_ENDIAN)
                if (header.int != 0x4a525633) return
                val sequence = header.long
                header.long // capture timestamp
                header.short // width
                header.short // height
                header.get() // quality
                val imageSize = header.int
                if (imageSize <= 0 || imageSize != payload.size - 29) return
                val receivedAt = System.nanoTime()
                listener.onFrame(payload.copyOfRange(29, payload.size)) {
                    if (generation == socketGeneration) {
                        webSocket.send(JSONObject().apply {
                            put("type", "frame_ack")
                            put("seq", sequence)
                            put("pipeline_ms", (System.nanoTime() - receivedAt) / 1_000_000.0)
                        }.toString())
                    }
                }
            }

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                if (generation == socketGeneration) listener.onStateChange(false)
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                if (generation == socketGeneration) listener.onStateChange(false)
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                if (generation == socketGeneration) listener.onStateChange(false)
            }
        })
    }

    fun closeWebSocket() {
        socketGeneration++
        activeSocket?.close(1000, "stop")
        activeSocket = null
    }

    /** Send mouse/keyboard control over the active WS for minimal latency (falls back to HTTP if not open). */
    fun sendControlOverWs(json: JSONObject): Boolean {
        val ws = activeSocket ?: return false
        return ws.send(json.toString())
    }

    // ── Snapshot ──────────────────────────────────────────────────────────────

    suspend fun getSnapshot(): Result<String> = withContext(Dispatchers.IO) {
        try {
            val resp = client.newCall(
                Request.Builder().url("$streamBaseUrl/stream/snap").get().build()
            ).execute()
            val raw = resp.body?.string() ?: ""
            if (resp.isSuccessful) {
                val b64 = JSONObject(raw).optString("image", "")
                if (b64.isNotEmpty()) Result.success(b64)
                else Result.failure(Exception("Empty frame"))
            } else Result.failure(Exception("HTTP ${resp.code}"))
        } catch (e: Exception) { Result.failure(e) }
    }

    // ── Screen info ───────────────────────────────────────────────────────────

    suspend fun getScreenInfo(): Result<Pair<Int, Int>> = withContext(Dispatchers.IO) {
        try {
            val resp = client.newCall(
                Request.Builder().url("$streamBaseUrl/screen/info").get().build()
            ).execute()
            val json = JSONObject(resp.body?.string() ?: "{}")
            Result.success(Pair(json.optInt("width", 1920), json.optInt("height", 1080)))
        } catch (e: Exception) { Result.failure(e) }
    }

    // ── Update config (quality/fps/resolution/adaptive) ─────────────────────────

    suspend fun updateConfig(
        quality: Int? = null,
        fps: Int? = null,
        width: Int? = null,
        height: Int? = null,
        adaptive: Boolean? = null
    ): Result<String> = withContext(Dispatchers.IO) {
        try {
            val json = JSONObject().apply {
                quality?.let { put("quality", it) }
                fps?.let { put("fps", it) }
                width?.let { put("width", it) }
                height?.let { put("height", it) }
                adaptive?.let { put("adaptive", it) }
            }.toString()
            val resp = client.newCall(
                Request.Builder().url("$streamBaseUrl/config")
                    .post(json.toRequestBody("application/json".toMediaType()))
                    .build()
            ).execute()
            Result.success(resp.body?.string() ?: "")
        } catch (e: Exception) { Result.failure(e) }
    }

    // ── Mouse ─────────────────────────────────────────────────────────────────

    suspend fun sendMouse(
        x: Int, y: Int,
        action: String,
        scrollDir: String = "down",
        scrollAmount: Int = 3
    ): Result<String> {
        val json = JSONObject().apply {
            put("kind", "mouse")
            put("x", x); put("y", y)
            put("action", action)
            put("scroll", scrollDir)
            put("amount", scrollAmount)
        }
        // Prefer WS control channel (lower latency); fall back to HTTP
        if (sendControlOverWs(json)) return Result.success("ws")
        return sendMouseHttp(x, y, action, scrollDir, scrollAmount)
    }

    private suspend fun sendMouseHttp(
        x: Int, y: Int, action: String, scrollDir: String, scrollAmount: Int
    ): Result<String> = withContext(Dispatchers.IO) {
        try {
            val json = JSONObject().apply {
                put("x", x); put("y", y)
                put("action", action)
                put("scroll", scrollDir)
                put("amount", scrollAmount)
            }.toString()
            val resp = client.newCall(
                Request.Builder().url("$streamBaseUrl/control/mouse")
                    .post(json.toRequestBody("application/json".toMediaType()))
                    .build()
            ).execute()
            Result.success(resp.body?.string() ?: "")
        } catch (e: Exception) { Result.failure(e) }
    }

    // ── Keyboard ──────────────────────────────────────────────────────────────

    suspend fun sendType(text: String): Result<String> {
        val json = JSONObject().apply {
            put("kind", "keyboard"); put("action", "type"); put("text", text)
        }
        if (sendControlOverWs(json)) return Result.success("ws")
        return sendKeyboardHttp(json)
    }

    suspend fun sendHotkey(keys: List<String>): Result<String> {
        val arr = JSONArray().apply { keys.forEach { put(it) } }
        val json = JSONObject().apply {
            put("kind", "keyboard"); put("action", "hotkey"); put("keys", arr)
        }
        if (sendControlOverWs(json)) return Result.success("ws")
        return sendKeyboardHttp(json)
    }

    suspend fun sendKey(key: String): Result<String> {
        val json = JSONObject().apply {
            put("kind", "keyboard"); put("action", "press"); put("text", key)
        }
        if (sendControlOverWs(json)) return Result.success("ws")
        return sendKeyboardHttp(json)
    }

    private suspend fun sendKeyboardHttp(jsonWithKind: JSONObject): Result<String> =
        withContext(Dispatchers.IO) {
            try {
                val json = JSONObject(jsonWithKind.toString()).apply { remove("kind") }.toString()
                val resp = client.newCall(
                    Request.Builder().url("$streamBaseUrl/control/keyboard")
                        .post(json.toRequestBody("application/json".toMediaType()))
                        .build()
                ).execute()
                Result.success(resp.body?.string() ?: "")
            } catch (e: Exception) { Result.failure(e) }
        }
}
