package com.hedremo.jarvisremote.phone

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/**
 * Resolves search queries to exact YouTube video IDs via the YouTube Data API v3, so Vesper can
 * open a specific video instead of stopping on the results page. Needs a free API key (stored
 * encrypted in SecureKeyStore). If no key is set, callers fall back to a plain search intent.
 */
class YouTubeClient(private val apiKeyProvider: suspend () -> String?) {

    private val http = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(20, TimeUnit.SECONDS)
        .build()

    data class Video(val id: String, val title: String)

    /** Top video for a free-text query. Uses the Data API if a key is set; otherwise scrapes. */
    suspend fun topVideo(query: String): Video? = withContext(Dispatchers.IO) {
        val key = apiKeyProvider()
        val viaApi = if (key != null) search(query, key, channelId = null) else null
        viaApi ?: scrapeTopVideo(query)   // fallback: quota gone / no key
    }

    /**
     * Smart no-API fallback: fetch YouTube's search results page and pull the first videoId out of
     * the embedded JSON. Works without a key or when the Data API quota is exhausted.
     */
    private fun scrapeTopVideo(query: String): Video? {
        return try {
            val url = "https://www.youtube.com/results?search_query=" +
                java.net.URLEncoder.encode(query, "UTF-8")
            val req = Request.Builder().url(url)
                .header("User-Agent", "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36")
                .header("Accept-Language", "en-US,en;q=0.9")
                .build()
            val html = http.newCall(req).execute().body?.string() ?: return null
            // The first "videoId":"XXXXXXXXXXX" in the page is the top result.
            val m = Regex("\"videoId\":\"([A-Za-z0-9_-]{11})\"").find(html) ?: return null
            val id = m.groupValues[1]
            // Grab a nearby title if present, else a generic label.
            val titleMatch = Regex("\"videoId\":\"$id\".{0,400}?\"text\":\"(.*?)\"")
                .find(html)?.groupValues?.getOrNull(1)
            Video(id, titleMatch ?: "video")
        } catch (e: Exception) { null }
    }

    /** Latest video from a channel (found by channel name). */
    suspend fun latestFromChannel(channelName: String): Video? = withContext(Dispatchers.IO) {
        val key = apiKeyProvider() ?: return@withContext null
        val channelId = findChannelId(channelName, key) ?: return@withContext null
        search(query = "", key = key, channelId = channelId, order = "date")
    }

    private fun search(query: String, key: String, channelId: String?, order: String = "relevance"): Video? {
        val url = buildString {
            append("https://www.googleapis.com/youtube/v3/search?part=snippet&type=video&maxResults=1")
            append("&order=$order")
            if (query.isNotBlank()) append("&q=").append(java.net.URLEncoder.encode(query, "UTF-8"))
            if (channelId != null) append("&channelId=$channelId")
            append("&key=$key")
        }
        return try {
            val resp = http.newCall(Request.Builder().url(url).build()).execute()
            val raw = resp.body?.string() ?: return null
            if (!resp.isSuccessful) return null
            val item = JSONObject(raw).optJSONArray("items")?.optJSONObject(0) ?: return null
            val id = item.optJSONObject("id")?.optString("videoId") ?: return null
            val title = item.optJSONObject("snippet")?.optString("title") ?: "video"
            Video(id, title)
        } catch (e: Exception) { null }
    }

    private fun findChannelId(name: String, key: String): String? {
        val url = "https://www.googleapis.com/youtube/v3/search?part=snippet&type=channel&maxResults=1" +
            "&q=${java.net.URLEncoder.encode(name, "UTF-8")}&key=$key"
        return try {
            val resp = http.newCall(Request.Builder().url(url).build()).execute()
            val raw = resp.body?.string() ?: return null
            if (!resp.isSuccessful) return null
            JSONObject(raw).optJSONArray("items")?.optJSONObject(0)
                ?.optJSONObject("id")?.optString("channelId")
        } catch (e: Exception) { null }
    }
}
