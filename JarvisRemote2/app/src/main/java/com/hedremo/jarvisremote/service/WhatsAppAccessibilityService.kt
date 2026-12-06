package com.hedremo.jarvisremote.service

import android.accessibilityservice.AccessibilityService
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import java.net.URLEncoder

/**
 * Sends WhatsApp messages by driving WhatsApp's own UI via accessibility actions. Scoped (via
 * accessibility_service_config.xml) to WhatsApp only. It never acts on its own — it only responds
 * to an explicit request routed through [request].
 *
 * Strategy: open the chat via a wa.me deep link with the message pre-filled, then poll the node
 * tree (WhatsApp takes 1-3s to load) for the send button, trying the most reliable selectors
 * first: the resource-id com.whatsapp:id/send, then a "Send" content description, then a
 * send-arrow-shaped clickable next to the text field. If the text didn't pre-fill, type it in
 * first. Reports a specific failure if nothing matches within the timeout, rather than tapping
 * the wrong thing.
 */
class WhatsAppAccessibilityService : AccessibilityService() {

    companion object {
        private const val TAG = "VesperWA"
        private const val POLL_MS = 400L
        private const val TIMEOUT_MS = 9000L

        private const val ID_SEND = "com.whatsapp:id/send"
        private const val ID_ENTRY = "com.whatsapp:id/entry"

        // Send button content descriptions across languages we support.
        private val SEND_DESCS = listOf("Send", "भेजें")

        @Volatile private var pending: PendingSend? = null
        @Volatile private var instance: WhatsAppAccessibilityService? = null

        data class PendingSend(
            val phoneOrNull: String?,
            val contact: String,
            val message: String,
            val onResult: (Boolean, String) -> Unit
        )

        fun isRunning(): Boolean = instance != null

        fun request(
            svcContext: android.content.Context,
            phoneOrNull: String?,
            contact: String,
            message: String,
            onResult: (Boolean, String) -> Unit
        ) {
            val svc = instance
            if (svc == null) {
                onResult(false, "WhatsApp automation isn't enabled. Turn on the accessibility service in Settings.")
                return
            }
            pending = PendingSend(phoneOrNull, contact, message, onResult)
            svc.startSend()
        }
    }

    private val handler = Handler(Looper.getMainLooper())
    private var deadline = 0L

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
        Log.i(TAG, "WhatsApp accessibility service connected")
    }

    override fun onDestroy() {
        super.onDestroy()
        if (instance === this) instance = null
    }

    override fun onInterrupt() {}

    private fun startSend() {
        val p = pending ?: return
        deadline = System.currentTimeMillis() + TIMEOUT_MS
        openChat(p.phoneOrNull, p.message)
        // Begin polling shortly after; WhatsApp needs a moment to render the chat.
        handler.postDelayed(::pollForSend, 1200)
    }

    private fun openChat(phoneOrNull: String?, message: String) {
        val encoded = URLEncoder.encode(message, "UTF-8")

        // Normalize: digits only, drop a leading 0. A bare 10-digit number is assumed Indian and
        // gets a 91 country code (wa.me requires the country code to open the exact chat).
        val digits = phoneOrNull?.filter { it.isDigit() }?.removePrefix("0").orEmpty()
        val number = when {
            digits.isEmpty() -> null
            digits.length == 10 -> "91$digits"
            else -> digits
        }

        // A number is required. Without it, wa.me shows the "forward to…" contact picker (the
        // overlay you saw) instead of the chat — so we refuse rather than land in the wrong place.
        if (number == null) {
            finish(false, "I don't have a valid number to open the chat. Save the contact's number (with country code) on the Contacts page.")
            return
        }

        // Open the exact chat with the message pre-filled. Opened inside WhatsApp, this lands
        // directly in the conversation and the send arrow appears once text is present.
        val waIntent = Intent(Intent.ACTION_VIEW, Uri.parse("https://wa.me/$number?text=$encoded")).apply {
            setPackage("com.whatsapp")
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        if (!tryStart(waIntent)) {
            finish(false, "Couldn't open WhatsApp — is it installed?")
        }
    }

    private fun tryStart(intent: Intent): Boolean = try {
        startActivity(intent)
        Log.i(TAG, "Launched WhatsApp via ${intent.action ?: intent.component}")
        true
    } catch (e: Exception) {
        Log.w(TAG, "Launch failed (${intent.action}): ${e.message}")
        false
    }

    /** Polls the live UI until the send button appears (or we time out). */
    private fun pollForSend() {
        val p = pending ?: return
        if (System.currentTimeMillis() > deadline) {
            val root = rootInActiveWindow
            Log.w(TAG, "TIMEOUT. window=${root?.packageName} entry=${firstById(root, ID_ENTRY) != null} " +
                "send=${firstById(root, ID_SEND) != null}")
            finish(false, "I opened WhatsApp but couldn't complete the send for ${p.contact} — the send button never appeared. Tell me and I'll show you what to fix.")
            return
        }

        val root = rootInActiveWindow
        if (root == null || (root.packageName != "com.whatsapp" && root.packageName != "com.whatsapp.w4b")) {
            handler.postDelayed(::pollForSend, POLL_MS)
            return
        }

        // The send arrow only exists once the input field has text. Make sure our text is in there
        // (wa.me usually pre-fills it; if not, type it ourselves). Re-type if it got cleared.
        val entry = firstById(root, ID_ENTRY) ?: findEditText(root)
        if (entry != null && entry.text.isNullOrBlank()) {
            val args = Bundle().apply {
                putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, p.message)
            }
            val ok = entry.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)
            Log.i(TAG, "typed message into entry: $ok")
            handler.postDelayed(::pollForSend, POLL_MS)   // let the send arrow render
            return
        }

        val send = firstById(root, ID_SEND)
            ?: SEND_DESCS.firstNotNullOfOrNull { findByContentDescription(root, it) }
            ?: findSendArrow(root)

        if (send != null && performClickable(send)) {
            Log.i(TAG, "clicked send for ${p.contact}")
            finish(true, "Message sent to ${p.contact}.")
            return
        }

        handler.postDelayed(::pollForSend, POLL_MS)
    }

    /**
     * Fallback send-button finder: a clickable image/button whose content-description mentions
     * "send", used if the resource-id and exact "Send"/"भेजें" descriptions don't match on this
     * WhatsApp build.
     */
    private fun findSendArrow(node: AccessibilityNodeInfo?): AccessibilityNodeInfo? {
        if (node == null) return null
        val cd = node.contentDescription?.toString()?.lowercase()
        val cls = node.className?.toString() ?: ""
        if (cd != null && cd.contains("send") &&
            (node.isClickable || cls.contains("Button") || cls.contains("Image"))) return node
        for (i in 0 until node.childCount) {
            findSendArrow(node.getChild(i))?.let { return it }
        }
        return null
    }

    // We drive everything from the poll loop, so events aren't required — but keep the hook light.
    override fun onAccessibilityEvent(event: AccessibilityEvent?) {}

    // ── Node helpers ────────────────────────────────────────────────────────────

    private fun firstById(root: AccessibilityNodeInfo, id: String): AccessibilityNodeInfo? =
        try { root.findAccessibilityNodeInfosByViewId(id)?.firstOrNull() } catch (e: Exception) { null }

    private fun findByContentDescription(node: AccessibilityNodeInfo?, desc: String): AccessibilityNodeInfo? {
        if (node == null) return null
        val cd = node.contentDescription?.toString()
        if (cd != null && cd.equals(desc, ignoreCase = true)) return node
        for (i in 0 until node.childCount) {
            findByContentDescription(node.getChild(i), desc)?.let { return it }
        }
        return null
    }

    private fun findEditText(node: AccessibilityNodeInfo?): AccessibilityNodeInfo? {
        if (node == null) return null
        if (node.className == "android.widget.EditText" && node.isEditable) return node
        for (i in 0 until node.childCount) {
            findEditText(node.getChild(i))?.let { return it }
        }
        return null
    }

    private fun performClickable(node: AccessibilityNodeInfo): Boolean {
        var n: AccessibilityNodeInfo? = node
        while (n != null) {
            if (n.isClickable) return n.performAction(AccessibilityNodeInfo.ACTION_CLICK)
            n = n.parent
        }
        return false
    }

    private fun finish(success: Boolean, message: String) {
        handler.removeCallbacks(::pollForSend)
        val p = pending ?: return
        pending = null
        p.onResult(success, message)
    }
}
