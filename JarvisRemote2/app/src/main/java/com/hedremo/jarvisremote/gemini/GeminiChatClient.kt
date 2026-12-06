package com.hedremo.jarvisremote.gemini

import android.util.Base64
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/**
 * Text + multimodal chat via Gemini's generateContent REST endpoint. Supports attaching an image
 * or file (sent inline as base64). Maintains conversation history so the chat is contextual.
 * Uses the same API key as the Live client (from SecureKeyStore).
 */
class GeminiChatClient(private val apiKeyProvider: suspend () -> String?) {

    // A vision-capable text model. Distinct from the Live audio model.
    private val model = "gemini-3-flash-preview"
    private val base = "https://generativelanguage.googleapis.com/v1beta/models"

    private val http = OkHttpClient.Builder()
        .connectTimeout(20, TimeUnit.SECONDS)
        .readTimeout(60, TimeUnit.SECONDS)
        .build()

    data class Attachment(val mimeType: String, val bytes: ByteArray)

    /** One turn: role is "user" or "model"; optional inline attachment. */
    data class Turn(val role: String, val text: String, val attachment: Attachment? = null)

    private val history = mutableListOf<Turn>()

    suspend fun send(text: String, attachment: Attachment? = null): Result<String> =
        withContext(Dispatchers.IO) {
            val key = apiKeyProvider()
            if (key.isNullOrBlank()) return@withContext Result.failure(Exception("No Gemini API key set. Add it in Settings."))

            history.add(Turn("user", text, attachment))

            val body = JSONObject().apply {
                put("systemInstruction", JSONObject().put("parts",
                    JSONArray().put(JSONObject().put("text", GeminiConfig.SYSTEM_INSTRUCTION))))
                put("contents", JSONArray().apply {
                    history.forEach { turn ->
                        put(JSONObject().apply {
                            put("role", turn.role)
                            put("parts", JSONArray().apply {
                                turn.attachment?.let { att ->
                                    put(JSONObject().put("inlineData", JSONObject().apply {
                                        put("mimeType", att.mimeType)
                                        put("data", Base64.encodeToString(att.bytes, Base64.NO_WRAP))
                                    }))
                                }
                                if (turn.text.isNotBlank())
                                    put(JSONObject().put("text", turn.text))
                            })
                        })
                    }
                })
            }

            try {
                val req = Request.Builder()
                    .url("$base/$model:generateContent")
                    .header("x-goog-api-key", key)
                    .post(body.toString().toRequestBody("application/json".toMediaType()))
                    .build()
                val resp = http.newCall(req).execute()
                val raw = resp.body?.string() ?: ""
                if (!resp.isSuccessful) {
                    return@withContext Result.failure(Exception("Gemini ${resp.code}: ${raw.take(200)}"))
                }
                val reply = JSONObject(raw)
                    .optJSONArray("candidates")?.optJSONObject(0)
                    ?.optJSONObject("content")?.optJSONArray("parts")
                    ?.let { parts ->
                        (0 until parts.length()).joinToString("") { parts.getJSONObject(it).optString("text") }
                    }?.trim().orEmpty()

                history.add(Turn("model", reply))
                Result.success(reply.ifBlank { "(no reply)" })
            } catch (e: Exception) {
                Result.failure(e)
            }
        }

    fun reset() = history.clear()
}
