package com.hedremo.jarvisremote.service

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.telephony.TelephonyManager
import com.hedremo.jarvisremote.memory.MemoryStore
import com.hedremo.jarvisremote.phone.ContactBook
import com.hedremo.jarvisremote.voice.Announcer
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

/**
 * Announces incoming calls by name. Fires on PHONE_STATE = RINGING, resolves the caller from
 * Vesper's ContactBook first (then system contacts if permitted), speaks it via TTS, and logs it
 * to memory so the user can later ask "whose call was that?". Deduped against rapid re-broadcasts.
 */
class IncomingCallReceiver : BroadcastReceiver() {

    companion object {
        private var lastNumber: String? = null
        private var lastAtMs = 0L
    }

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != TelephonyManager.ACTION_PHONE_STATE_CHANGED) return
        val state = intent.getStringExtra(TelephonyManager.EXTRA_STATE) ?: return
        if (state != TelephonyManager.EXTRA_STATE_RINGING) return

        val number = intent.getStringExtra(TelephonyManager.EXTRA_INCOMING_NUMBER)?.trim().orEmpty()

        val now = System.currentTimeMillis()
        if (number == lastNumber && now - lastAtMs < 5000) return
        lastNumber = number; lastAtMs = now

        val appContext = context.applicationContext
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
        scope.launch {
            val name = resolveName(appContext, number)
            val who = name ?: (number.ifBlank { "an unknown number" })
            val announcer = Announcer(appContext)
            announcer.speak("Incoming call from $who.")

            MemoryStore(appContext).add(
                kind = MemoryStore.Kind.MESSAGE,
                text = "Incoming call from $who" + if (name != null && number.isNotBlank()) " ($number)" else "",
                source = who,
                timestampMs = now
            )
        }
    }

    private suspend fun resolveName(context: Context, number: String): String? {
        if (number.isBlank()) return null
        // Vesper's own contacts first (no permission needed).
        ContactBook(context).findName(number)?.let { return it }

        // Then system contacts, if READ_CONTACTS is granted.
        return try {
            val uri = android.net.Uri.withAppendedPath(
                android.provider.ContactsContract.PhoneLookup.CONTENT_FILTER_URI,
                android.net.Uri.encode(number)
            )
            context.contentResolver.query(
                uri,
                arrayOf(android.provider.ContactsContract.PhoneLookup.DISPLAY_NAME),
                null, null, null
            )?.use { c -> if (c.moveToFirst()) c.getString(0) else null }
        } catch (e: SecurityException) {
            null
        } catch (e: Exception) {
            null
        }
    }
}
