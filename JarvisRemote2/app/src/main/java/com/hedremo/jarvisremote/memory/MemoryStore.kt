package com.hedremo.jarvisremote.memory

import android.content.Context
import androidx.datastore.core.DataStore
import androidx.datastore.preferences.core.Preferences
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

private val Context.memoryDataStore: DataStore<Preferences> by preferencesDataStore(name = "vesper_memory")

/**
 * Vesper's on-device "brain". Stores timestamped memory entries locally — facts the user
 * tells it, messages seen in the user's presence, and tasks it performed. Nothing leaves the
 * device except what is actively spoken into a Gemini session. Backed by a JSON blob in
 * DataStore (keeps dependencies light; capped to the most recent MAX_ENTRIES).
 */
class MemoryStore(private val context: Context) {

    enum class Kind { FACT, MESSAGE, TASK, NOTE }

    data class Entry(
        val id: Long,
        val kind: Kind,
        val text: String,
        val source: String,   // e.g. contact name, app package, or "user"
        val timestamp: Long
    )

    companion object {
        private const val MAX_ENTRIES = 500
        private val PREF_ENTRIES = stringPreferencesKey("entries_json")
    }

    suspend fun add(kind: Kind, text: String, source: String, timestampMs: Long) = withContext(Dispatchers.IO) {
        val current = loadAll().toMutableList()
        current.add(0, Entry(timestampMs, kind, text, source, timestampMs))
        while (current.size > MAX_ENTRIES) current.removeAt(current.size - 1)
        save(current)
    }

    suspend fun all(): List<Entry> = loadAll()

    suspend fun recent(limit: Int): List<Entry> = loadAll().take(limit)

    /** Naive substring recall — good enough for "what did X message about" style lookups. */
    suspend fun search(query: String, limit: Int = 20): List<Entry> {
        val q = query.trim().lowercase()
        if (q.isBlank()) return recent(limit)
        return loadAll().filter {
            it.text.lowercase().contains(q) || it.source.lowercase().contains(q)
        }.take(limit)
    }

    /** Compact context block Vesper can feed into a Gemini session's system instruction. */
    suspend fun asContextBlock(limit: Int = 40): String {
        val entries = recent(limit)
        if (entries.isEmpty()) return "No stored memories yet."
        return entries.joinToString("\n") { e ->
            "[${e.kind.name.lowercase()}] (${e.source}) ${e.text}"
        }
    }

    suspend fun clear() = withContext(Dispatchers.IO) {
        context.memoryDataStore.edit { it.remove(PREF_ENTRIES) }
    }

    private suspend fun loadAll(): List<Entry> = withContext(Dispatchers.IO) {
        val raw = context.memoryDataStore.data.first()[PREF_ENTRIES] ?: return@withContext emptyList()
        try {
            val arr = JSONArray(raw)
            (0 until arr.length()).map { i ->
                val o = arr.getJSONObject(i)
                Entry(
                    id = o.getLong("id"),
                    kind = Kind.valueOf(o.getString("kind")),
                    text = o.getString("text"),
                    source = o.getString("source"),
                    timestamp = o.getLong("timestamp")
                )
            }
        } catch (e: Exception) {
            emptyList()
        }
    }

    private suspend fun save(entries: List<Entry>) = withContext(Dispatchers.IO) {
        val arr = JSONArray()
        entries.forEach { e ->
            arr.put(JSONObject().apply {
                put("id", e.id)
                put("kind", e.kind.name)
                put("text", e.text)
                put("source", e.source)
                put("timestamp", e.timestamp)
            })
        }
        context.memoryDataStore.edit { it[PREF_ENTRIES] = arr.toString() }
    }
}
