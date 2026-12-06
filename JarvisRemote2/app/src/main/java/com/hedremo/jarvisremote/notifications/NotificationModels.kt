package com.hedremo.jarvisremote.notifications

import java.text.Normalizer
import java.util.Locale

/** Messaging sources that can be observed through Android's notification-listener API. */
enum class MessagingApp(
    val displayName: String,
    internal val packageNames: Set<String>,
    private val aliases: Set<String>
) {
    WHATSAPP(
        displayName = "WhatsApp",
        packageNames = setOf("com.whatsapp", "com.whatsapp.w4b"),
        aliases = setOf("whatsapp", "whats app", "wa", "whatsapp business")
    ),
    INSTAGRAM(
        displayName = "Instagram",
        packageNames = setOf("com.instagram.android"),
        aliases = setOf("instagram", "insta", "ig")
    ),
    SMS(
        displayName = "SMS",
        packageNames = setOf(
            "com.google.android.apps.messaging",
            "com.samsung.android.messaging",
            "com.android.mms",
            "com.android.messaging"
        ),
        aliases = setOf("sms", "text", "text message", "messages", "message")
    );

    fun matches(query: String?): Boolean {
        val normalizedQuery = normalizeForMatch(query.orEmpty())
        if (normalizedQuery.isBlank()) return true
        return aliases.any { alias ->
            val normalizedAlias = normalizeForMatch(alias)
            normalizedAlias == normalizedQuery ||
                normalizedAlias.contains(normalizedQuery) ||
                normalizedQuery.contains(normalizedAlias)
        }
    }

    companion object {
        fun fromPackageName(packageName: String, defaultSmsPackage: String? = null): MessagingApp? =
            values().firstOrNull { packageName in it.packageNames }
                ?: SMS.takeIf { !defaultSmsPackage.isNullOrBlank() && packageName == defaultSmsPackage }
    }
}

/**
 * A bounded, on-device preview of a captured message. Notification action objects are deliberately
 * not represented here because they must never be serialized or logged.
 */
data class InboxMessage(
    val id: String,
    val app: MessagingApp,
    val sender: String,
    val replyTarget: String,
    val conversationTitle: String?,
    val preview: String,
    val receivedAtMs: Long,
    val isGroupConversation: Boolean,
    val canReply: Boolean
) {
    fun privacySafeSummary(maxPreviewChars: Int = 160): String {
        val safeLimit = maxPreviewChars.coerceIn(24, 320)
        val cleanPreview = preview.replace(Regex("\\s+"), " ").trim()
        val clipped = if (cleanPreview.length <= safeLimit) cleanPreview
        else cleanPreview.take(safeLimit - 3).trimEnd() + "..."
        val from = if (isGroupConversation && !conversationTitle.isNullOrBlank()) {
            "$sender in $conversationTitle"
        } else {
            sender
        }
        return "${app.displayName} from $from: $clipped"
    }
}

data class InboxStatus(
    val notificationAccessGranted: Boolean,
    val listenerConnected: Boolean,
    val stealthInboxEnabled: Boolean,
    val capturedMessageCount: Int,
    val sourceNotificationsMustRemainEnabled: Boolean = true,
    val limitation: String = SOURCE_NOTIFICATION_LIMITATION
) {
    companion object {
        const val SOURCE_NOTIFICATION_LIMITATION =
            "WhatsApp, Instagram, or the SMS app must still be allowed to post notifications. " +
                "Stealth Inbox captures an incoming notification and then dismisses it; Android " +
                "cannot deliver messages whose source-app notifications are fully disabled."
    }
}

enum class ReplyStatus {
    SENT,
    NOT_FOUND,
    AMBIGUOUS,
    NEEDS_GROUP_CONFIRMATION,
    UNSUPPORTED,
    INVALID_REQUEST,
    FAILED
}

data class ReplyOutcome(
    val status: ReplyStatus,
    val message: String,
    val target: InboxMessage? = null,
    val candidates: List<InboxMessage> = emptyList()
) {
    val wasSent: Boolean get() = status == ReplyStatus.SENT
}

internal fun normalizeForMatch(value: String): String {
    val withoutMarks = Normalizer.normalize(value, Normalizer.Form.NFD)
        .replace(Regex("\\p{Mn}+"), "")
    return withoutMarks
        .lowercase(Locale.ROOT)
        .replace(Regex("[^a-z0-9]+"), " ")
        .trim()
        .replace(Regex("\\s+"), " ")
}
