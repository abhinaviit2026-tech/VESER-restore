package com.hedremo.jarvisremote.phone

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

private val Context.contactsDataStore: DataStore<Preferences> by preferencesDataStore(name = "vesper_contacts")

/**
 * Vesper's own address book — names + numbers the user saves in-app, independent of system
 * contacts (which need READ_CONTACTS and may be empty). When the user says "call Mom", Vesper
 * looks the number up here first.
 */
class ContactBook(private val context: Context) {

    data class Contact(val name: String, val number: String)

    companion object {
        private val PREF = stringPreferencesKey("contacts_json")
    }

    suspend fun all(): List<Contact> = withContext(Dispatchers.IO) {
        val raw = context.contactsDataStore.data.first()[PREF] ?: return@withContext emptyList()
        try {
            val arr = JSONArray(raw)
            (0 until arr.length()).map {
                val o = arr.getJSONObject(it)
                Contact(o.getString("name"), o.getString("number"))
            }
        } catch (e: Exception) { emptyList() }
    }

    suspend fun save(name: String, number: String) = withContext(Dispatchers.IO) {
        val cleaned = number.filter { it.isDigit() || it == '+' }
        val list = all().filterNot { it.name.equals(name, ignoreCase = true) }.toMutableList()
        list.add(Contact(name.trim(), cleaned))
        persist(list)
    }

    suspend fun delete(name: String) = withContext(Dispatchers.IO) {
        persist(all().filterNot { it.name.equals(name, ignoreCase = true) })
    }

    /** Fuzzy name lookup: exact first, then contains. Returns the number or null. */
    suspend fun findNumber(nameOrNumber: String): String? {
        val q = nameOrNumber.trim()
        // If they already gave a number, use it directly.
        val digits = q.filter { it.isDigit() || it == '+' }
        if (digits.length >= 7 && q.count { it.isDigit() } >= q.length - 3) return digits

        val contacts = all()
        val lower = q.lowercase()
        return contacts.firstOrNull { it.name.equals(q, ignoreCase = true) }?.number
            ?: contacts.firstOrNull { it.name.lowercase().contains(lower) }?.number
    }

    suspend fun findName(number: String): String? {
        val digits = number.filter { it.isDigit() }
        if (digits.isEmpty()) return null
        return all().firstOrNull { c ->
            val cd = c.number.filter { it.isDigit() }
            cd.isNotEmpty() && (cd.endsWith(digits.takeLast(10)) || digits.endsWith(cd.takeLast(10)))
        }?.name
    }

    private suspend fun persist(list: List<Contact>) {
        val arr = JSONArray()
        list.forEach { arr.put(JSONObject().apply { put("name", it.name); put("number", it.number) }) }
        context.contactsDataStore.edit { it[PREF] = arr.toString() }
    }
}
