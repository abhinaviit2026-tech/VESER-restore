package com.hedremo.jarvisremote.call

import android.util.Log
import kotlinx.coroutines.*
import okhttp3.*
import okio.ByteString
import okio.ByteString.Companion.toByteString
import java.nio.ByteBuffer
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicLong

class CallAudioStreamer {
    private val TAG = "CallAudioStreamer"
    
    private var webSocket: WebSocket? = null
    private val client = OkHttpClient.Builder()
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .pingInterval(10, TimeUnit.SECONDS)
        .build()
        
    private var scope = CoroutineScope(Dispatchers.IO + SupervisorJob())
    var onRemoteAudio: ((ByteArray) -> Unit)? = null
    
    private val sequenceNumber = AtomicLong(0)
    
    fun connect(host: String, port: Int = 8770, token: String) {
        disconnect()
        scope = CoroutineScope(Dispatchers.IO + SupervisorJob())
        
        val url = "ws://$host:$port/call_audio?token=$token"
        val request = Request.Builder().url(url).build()
        
        webSocket = client.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                Log.i(TAG, "WebSocket connected")
            }

            override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                val data = bytes.toByteArray()
                if (data.size >= 20) {
                    val magic = String(data, 0, 4)
                    if (magic == "VCA1") {
                        val payload = data.copyOfRange(20, data.size)
                        onRemoteAudio?.invoke(payload)
                    }
                }
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                Log.i(TAG, "WebSocket closed: $reason")
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                Log.e(TAG, "WebSocket failure", t)
            }
        })
    }
    
    fun disconnect() {
        scope.cancel()
        webSocket?.close(1000, "Disconnecting")
        webSocket = null
        sequenceNumber.set(0)
    }
    
    fun sendAudio(pcm16: ByteArray) {
        val ws = webSocket ?: return
        
        val headerSize = 20
        val buffer = ByteBuffer.allocate(headerSize + pcm16.size)
        buffer.put("VCA1".toByteArray())
        buffer.putLong(sequenceNumber.getAndIncrement())
        buffer.putInt(16000) // Sample rate
        buffer.putShort(1) // Channels
        buffer.putShort(16) // Bits per sample
        buffer.put(pcm16)
        
        ws.send(buffer.array().toByteString())
    }
}
