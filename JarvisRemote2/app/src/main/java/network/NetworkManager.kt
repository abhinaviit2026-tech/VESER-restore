package com.hedremo.jarvisremote.network

import com.hedremo.jarvisremote.model.ConnectionConfig
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import java.util.concurrent.TimeUnit
import java.io.File
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.Inet4Address
import java.net.InetAddress
import java.net.NetworkInterface
import java.net.SocketTimeoutException
import java.net.URI

object NetworkManager {

    enum class Mode { WIFI, REMOTE }

    var mode: Mode = Mode.WIFI
    /** Must match JARVIS_TOKEN on the PC. Override this from pairing/settings. */
    var authToken: String = ""
        set(value) { field = value; StreamManager.authToken = value }

    /**
     * Single address field used for both JARVIS commands (port 5000) and
     * the screen-stream server (port 8766, derived automatically).
     * Setting this also updates StreamManager so the user only enters
     * ONE address in the Connection screen.
     */
    var serverAddress: String = "192.168.1.100:5000"
        set(value) {
            field = value
            StreamManager.streamAddress = value
        }

    var onJarvisReply: ((String) -> Unit)? = null
    var onConnectionChange: ((Boolean) -> Unit)? = null

    private var _isConnected = false

    private val httpClient = OkHttpClient.Builder()
        .addInterceptor { chain ->
            chain.proceed(chain.request().newBuilder().header("X-Jarvis-Token", authToken).build())
        }
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(140, TimeUnit.SECONDS)
        .writeTimeout(10, TimeUnit.SECONDS)
        .build()
    private val quickClient = httpClient.newBuilder().callTimeout(3, TimeUnit.SECONDS).build()
    private val swiggyImages = OkHttpClient.Builder().callTimeout(8, TimeUnit.SECONDS)
        .followRedirects(false).followSslRedirects(false).build()

    suspend fun swiggyImage(url: String): Bitmap? = withContext(Dispatchers.IO) {
        swiggyImages.newCall(Request.Builder().url(url).build()).execute().use { response ->
            val body = response.body ?: return@withContext null
            if (!response.isSuccessful || body.contentLength() !in 1L..3_000_000L ||
                body.contentType()?.type != "image") return@withContext null
            val bytes = body.bytes()
            BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
        }
    }

    suspend fun swiggy(payload: JSONObject): JSONObject = withContext(Dispatchers.IO) {
        val client = if (payload.optString("action") == "status") quickClient else httpClient
        val request = Request.Builder().url("$baseUrl/mobile/swiggy")
            .post(payload.toString().toRequestBody("application/json".toMediaType())).build()
        client.newCall(request).execute().use { response ->
            val result = JSONObject(response.body?.string().orEmpty())
            check(response.isSuccessful) { result.optString("error", "Swiggy request failed") }
            result
        }
    }

    val baseUrl: String
        get() {
            val addr = serverAddress.trim().trimEnd('/')
            return when {
                addr.startsWith("http://") || addr.startsWith("https://") -> addr
                mode == Mode.WIFI -> "http://$addr"
                else -> "https://$addr"
            }
        }

    fun applyConnection(config: ConnectionConfig) {
        mode = if (config.mode == ConnectionConfig.Mode.REMOTE) Mode.REMOTE else Mode.WIFI
        serverAddress = config.resolvedUrl
        authToken = config.authToken
    }

    @Volatile
    var lastAuthRejected = false
        private set

    val isConnected: Boolean get() = _isConnected

    fun connectWebSocket() { /* HTTP only */ }
    fun disconnectWebSocket() {
        _isConnected = false
        onConnectionChange?.invoke(false)
    }

    // ── Ping ──────────────────────────────────────────────────────────────────

    suspend fun ping(): Boolean = withContext(Dispatchers.IO) {
        try {
            quickClient.newCall(
                Request.Builder().url("$baseUrl/ping").get().build()
            ).execute().use { response ->
                lastAuthRejected = response.code == 401 || response.code == 403
                val success = response.isSuccessful
                _isConnected = success
                onConnectionChange?.invoke(success)
                success
            }
        } catch (e: Exception) {
            lastAuthRejected = false
            _isConnected = false
            onConnectionChange?.invoke(false)
            false
        }
    }

    private val discoveryClient = OkHttpClient.Builder().callTimeout(3, TimeUnit.SECONDS).build()

    private fun isServerReachable(hostPort: String): Boolean {
        return try {
            discoveryClient.newCall(
                Request.Builder().url("http://$hostPort/ping").get().build()
            ).execute().use { response ->
                response.isSuccessful || response.code == 401
            }
        } catch (_: Exception) {
            false
        }
    }

    /**
     * Discover VESPER on the local Wi-Fi network over UDP port 5055 (no USB required).
     * Listens for both immediate probe replies and PC outbound beacons, then verifies
     * TCP reachability on the advertised port.
     */
    suspend fun discoverPcServer(timeoutMs: Long = 2600L): String? = withContext(Dispatchers.IO) {
        val discoveryPort = 5055
        val socket = runCatching {
            DatagramSocket(discoveryPort).apply { reuseAddress = true }
        }.getOrElse {
            runCatching { DatagramSocket() }.getOrNull()
        } ?: return@withContext null

        try {
            socket.broadcast = true
            socket.soTimeout = 450
            val probe = "VESPER_DISCOVER_V1".toByteArray(Charsets.UTF_8)
            val targets = linkedSetOf<InetAddress>()
            runCatching { targets.add(InetAddress.getByName("255.255.255.255")) }
            runCatching {
                val ifaces = NetworkInterface.getNetworkInterfaces()
                while (ifaces.hasMoreElements()) {
                    val iface = ifaces.nextElement()
                    if (!iface.isUp || iface.isLoopback) continue
                    for (addr in iface.interfaceAddresses) {
                        val bcast = addr.broadcast
                        if (bcast is Inet4Address) targets.add(bcast)
                    }
                }
            }
            for (target in targets) {
                runCatching { socket.send(DatagramPacket(probe, probe.size, target, discoveryPort)) }
            }

            val buf = ByteArray(2048)
            val deadline = System.currentTimeMillis() + timeoutMs
            while (System.currentTimeMillis() < deadline) {
                val packet = DatagramPacket(buf, buf.size)
                try {
                    socket.receive(packet)
                } catch (_: SocketTimeoutException) {
                    continue
                }
                val text = String(packet.data, 0, packet.length, Charsets.UTF_8).trim()
                val json = runCatching { JSONObject(text) }.getOrNull() ?: continue
                if (json.optString("service") != "vesper_jarvis") continue
                val port = json.optInt("port", 5000).coerceIn(1, 65535)
                val candidates = linkedSetOf<String>()
                packet.address?.hostAddress?.takeIf { it.isNotBlank() && !it.startsWith("127.") }?.let {
                    candidates.add("$it:$port")
                }
                val arr = json.optJSONArray("ips")
                if (arr != null) {
                    for (i in 0 until arr.length()) {
                        val ip = arr.optString(i).trim()
                        if (ip.isNotBlank() && !ip.startsWith("127.")) candidates.add("$ip:$port")
                    }
                }
                for (candidate in candidates) {
                    if (isServerReachable(candidate)) return@withContext candidate
                }
            }
            null
        } catch (_: Exception) {
            null
        } finally {
            runCatching { socket.close() }
        }
    }

    suspend fun pair(code: String, deviceName: String): Result<String> = pair(baseUrl, code, deviceName)

    suspend fun pair(host: String, code: String, deviceName: String): Result<String> = withContext(Dispatchers.IO) {
        try {
            val json = JSONObject().apply { put("code", code); put("name", deviceName) }.toString()
            val response = discoveryClient.newCall(Request.Builder().url("${host.trimEnd('/')}/pair")
                .post(json.toRequestBody("application/json".toMediaType())).build()).execute()
            val body = JSONObject(response.body?.string() ?: "{}")
            if (!response.isSuccessful) return@withContext Result.failure(Exception(body.optString("error", "Pairing failed")))
            val token = body.optString("token")
            if (token.isBlank()) Result.failure(Exception("PC returned no device token"))
            else { authToken = token; Result.success(token) }
        } catch (e: Exception) { Result.failure(e) }
    }

    // ── Send Command ──────────────────────────────────────────────────────────

    suspend fun sendCommand(command: String): Result<String> = withContext(Dispatchers.IO) {
        try {
            val json = JSONObject().apply {
                put("command", command)
                put("source", "android_remote")
            }.toString()
            val response = httpClient.newCall(
                Request.Builder().url("$baseUrl/command")
                    .post(json.toRequestBody("application/json".toMediaType()))
                    .build()
            ).execute()
            val raw = response.body?.string() ?: ""
            if (response.isSuccessful) {
                val reply = runCatching { JSONObject(raw).optString("reply", raw) }.getOrDefault(raw)
                onJarvisReply?.invoke(reply)
                Result.success(reply)
            } else Result.failure(Exception(runCatching {
                JSONObject(raw).optString("error", "Server ${response.code}")
            }.getOrDefault("Server ${response.code}")))
        } catch (e: Exception) { Result.failure(e) }
    }

    // ── Chat ──────────────────────────────────────────────────────────────────

    suspend fun sendChat(message: String): Result<String> = withContext(Dispatchers.IO) {
        try {
            val json = JSONObject().apply { put("message", message) }.toString()
            val response = httpClient.newCall(
                Request.Builder().url("$baseUrl/chat")
                    .post(json.toRequestBody("application/json".toMediaType()))
                    .build()
            ).execute()
            val raw = response.body?.string() ?: ""
            if (response.isSuccessful) {
                val reply = runCatching { JSONObject(raw).optString("reply", raw) }.getOrDefault(raw)
                Result.success(reply)
            } else {
                // Fallback to /command if /chat not available
                sendCommand(message)
            }
        } catch (e: Exception) {
            sendCommand(message)
        }
    }

    data class ModelHandoff(val eventId: String, val jobId: String, val name: String, val publishedAtMs: Long)

    suspend fun publishModelPose(jobId: String, theta: Double, phi: Double, zoom: Double) =
        withContext(Dispatchers.IO) {
            val body = JSONObject().put("job_id", jobId)
                .put("orbit", JSONArray(listOf(theta, phi, zoom)))
            try {
                quickClient.newCall(Request.Builder().url("$baseUrl/mobile/model/pose")
                    .post(body.toString().toRequestBody("application/json".toMediaType()))
                    .build()).execute().close()
            } catch (_: java.io.IOException) { }
        }

    suspend fun latestModelHandoff(): ModelHandoff? = withContext(Dispatchers.IO) {
        try {
            quickClient.newCall(Request.Builder().url("$baseUrl/mobile/model/latest").get().build())
                .execute().use { response ->
                    if (!response.isSuccessful) return@withContext null
                    val record = JSONObject(response.body?.string() ?: "{}")
                    val eventId = record.optString("event_id")
                    val jobId = record.optString("job_id")
                    if (eventId.isBlank() || !jobId.matches(Regex("[a-f0-9]{32}"))) null
                    else ModelHandoff(eventId, jobId, record.optString("name", "VESPER model"),
                        record.optLong("published_at_ms", 0))
                }
        } catch (_: Exception) { null }
    }

    suspend fun downloadModel(jobId: String, cacheDir: File): Result<File> = withContext(Dispatchers.IO) {
        if (!jobId.matches(Regex("[a-f0-9]{32}")))
            return@withContext Result.failure(IllegalArgumentException("Invalid model ID"))
        try {
            val target = File(cacheDir, "vesper-$jobId.glb")
            if (target.isFile && target.length() > 0) return@withContext Result.success(target)
            val temporary = File(cacheDir, "vesper-$jobId.tmp")
            httpClient.newCall(Request.Builder()
                .url("$baseUrl/mobile/model/$jobId/model.glb").get().build()).execute().use { response ->
                if (!response.isSuccessful) throw IllegalStateException("Model download failed: HTTP ${response.code}")
                val maxBytes = 250L * 1024 * 1024
                if ((response.body?.contentLength() ?: 0L) > maxBytes)
                    throw IllegalStateException("Model is too large for mobile viewing")
                response.body?.byteStream()?.use { input ->
                    temporary.outputStream().use { output ->
                        val buffer = ByteArray(64 * 1024)
                        var total = 0L
                        while (true) {
                            val count = input.read(buffer)
                            if (count < 0) break
                            total += count
                            if (total > maxBytes) throw IllegalStateException("Model is too large for mobile viewing")
                            output.write(buffer, 0, count)
                        }
                    }
                } ?: throw IllegalStateException("Empty model response")
            }
            if (temporary.length() == 0L || !temporary.renameTo(target))
                throw IllegalStateException("Could not save model")
            Result.success(target)
        } catch (error: Exception) {
            File(cacheDir, "vesper-$jobId.tmp").delete()
            Result.failure(error)
        }
    }

    suspend fun pendingAtlasRoute(): JSONObject? = withContext(Dispatchers.IO) {
        try {
            val remote = URI(baseUrl)
            val url = "${remote.scheme}://${remote.host}:8771/device/route/pending"
            quickClient.newCall(Request.Builder().url(url).get().build()).execute().use { response ->
                if (!response.isSuccessful) null
                else JSONObject(response.body?.string() ?: "{}").optJSONObject("event")
            }
        } catch (_: Exception) { null }
    }

    // ── Activate JARVIS ───────────────────────────────────────────────────────

    suspend fun activateJarvis(): Result<String> = withContext(Dispatchers.IO) {
        try {
            val json = JSONObject().apply {
                put("command", "activate jarvis")
                put("wake_word", "hey vesper")
                put("source", "android_remote")
            }.toString()
            val response = httpClient.newCall(
                Request.Builder().url("$baseUrl/activate")
                    .post(json.toRequestBody("application/json".toMediaType()))
                    .build()
            ).execute()
            val raw = response.body?.string() ?: ""
            if (response.isSuccessful)
                Result.success(runCatching { JSONObject(raw).optString("reply", raw) }.getOrDefault(raw))
            else Result.failure(Exception("HTTP ${response.code}"))
        } catch (e: Exception) { Result.failure(e) }
    }

    // ── Screen Snapshot ───────────────────────────────────────────────────────

    suspend fun getScreenSnapshot(): Result<String> = withContext(Dispatchers.IO) {
        try {
            val response = httpClient.newCall(
                Request.Builder().url("$baseUrl/screen/snapshot?q=40").get().build()
            ).execute()
            val raw = response.body?.string() ?: ""
            if (response.isSuccessful) {
                val b64 = JSONObject(raw).optString("image", "")
                if (b64.isNotEmpty()) Result.success(b64)
                else Result.failure(Exception("Empty image"))
            } else Result.failure(Exception("HTTP ${response.code}"))
        } catch (e: Exception) { Result.failure(e) }
    }

    // ── Screen Info ───────────────────────────────────────────────────────────

    suspend fun getScreenInfo(): Result<Pair<Int, Int>> = withContext(Dispatchers.IO) {
        try {
            val response = httpClient.newCall(
                Request.Builder().url("$baseUrl/screen/info").get().build()
            ).execute()
            val raw = response.body?.string() ?: ""
            val json = JSONObject(raw)
            Result.success(Pair(json.optInt("width", 1920), json.optInt("height", 1080)))
        } catch (e: Exception) { Result.failure(e) }
    }

    // ── Mouse Control ─────────────────────────────────────────────────────────

    suspend fun sendMouseAction(
        x: Int, y: Int,
        action: String,
        scrollDir: String = "down",
        scrollAmount: Int = 3
    ): Result<String> = withContext(Dispatchers.IO) {
        try {
            val json = JSONObject().apply {
                put("x", x); put("y", y)
                put("action", action)
                put("scroll", scrollDir)
                put("amount", scrollAmount)
            }.toString()
            val response = httpClient.newCall(
                Request.Builder().url("$baseUrl/control/mouse")
                    .post(json.toRequestBody("application/json".toMediaType()))
                    .build()
            ).execute()
            val raw = response.body?.string() ?: ""
            if (response.isSuccessful) Result.success(raw)
            else Result.failure(Exception("HTTP ${response.code}"))
        } catch (e: Exception) { Result.failure(e) }
    }

    // ── Keyboard Control ──────────────────────────────────────────────────────

    suspend fun sendKeyboardType(text: String): Result<String> = withContext(Dispatchers.IO) {
        try {
            val json = JSONObject().apply {
                put("action", "type"); put("text", text)
            }.toString()
            val response = httpClient.newCall(
                Request.Builder().url("$baseUrl/control/keyboard")
                    .post(json.toRequestBody("application/json".toMediaType()))
                    .build()
            ).execute()
            Result.success(response.body?.string() ?: "")
        } catch (e: Exception) { Result.failure(e) }
    }

    suspend fun sendKeyboardHotkey(keys: List<String>): Result<String> = withContext(Dispatchers.IO) {
        try {
            val arr = JSONArray().apply { keys.forEach { put(it) } }
            val json = JSONObject().apply {
                put("action", "hotkey"); put("keys", arr)
            }.toString()
            val response = httpClient.newCall(
                Request.Builder().url("$baseUrl/control/keyboard")
                    .post(json.toRequestBody("application/json".toMediaType()))
                    .build()
            ).execute()
            Result.success(response.body?.string() ?: "")
        } catch (e: Exception) { Result.failure(e) }
    }

    suspend fun sendKeyboardPress(key: String): Result<String> = withContext(Dispatchers.IO) {
        try {
            val json = JSONObject().apply {
                put("action", "press"); put("text", key)
            }.toString()
            val response = httpClient.newCall(
                Request.Builder().url("$baseUrl/control/keyboard")
                    .post(json.toRequestBody("application/json".toMediaType()))
                    .build()
            ).execute()
            Result.success(response.body?.string() ?: "")
        } catch (e: Exception) { Result.failure(e) }
    }

    // ── App List ──────────────────────────────────────────────────────────────

    suspend fun fetchAppList(): List<String> = withContext(Dispatchers.IO) {
        try {
            val response = httpClient.newCall(
                Request.Builder().url("$baseUrl/apps/list").get().build()
            ).execute()
            val raw = response.body?.string() ?: return@withContext emptyList()
            val arr = JSONObject(raw).optJSONArray("apps") ?: return@withContext emptyList()
            (0 until arr.length()).map { arr.getString(it) }
        } catch (e: Exception) { emptyList() }
    }
}
