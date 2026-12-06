package com.hedremo.jarvisremote.notifications

import android.app.Notification
import android.app.PendingIntent
import android.app.RemoteInput
import android.os.Build
import android.os.Bundle
import android.service.notification.StatusBarNotification

internal data class ReplyHandle(
    val pendingIntent: PendingIntent,
    val remoteInputs: List<RemoteInput>,
    val notificationKey: String
)

internal data class ParsedMessageNotification(
    val app: MessagingApp,
    val sender: String,
    val replyTarget: String,
    val conversationTitle: String?,
    val preview: String,
    val receivedAtMs: Long,
    val isGroupConversation: Boolean,
    val notificationKey: String,
    val replyHandle: ReplyHandle?
)

internal object NotificationCaptureParser {

    fun parse(sbn: StatusBarNotification, defaultSmsPackage: String?): ParsedMessageNotification? {
        val app = MessagingApp.fromPackageName(
            packageName = sbn.packageName ?: return null,
            defaultSmsPackage = defaultSmsPackage
        ) ?: return null
        val notification = sbn.notification ?: return null
        if (notification.flags and Notification.FLAG_GROUP_SUMMARY != 0) return null
        if (notification.category == Notification.CATEGORY_CALL) return null

        val extras = notification.extras ?: return null
        val title = firstText(
            extras.getCharSequence(Notification.EXTRA_TITLE_BIG),
            extras.getCharSequence(Notification.EXTRA_TITLE)
        )
        val conversationTitle = extras.getCharSequence(Notification.EXTRA_CONVERSATION_TITLE)
            ?.toString()?.cleanMetadata()?.ifBlank { null }
        val latestMessage = latestMessagingStyleMessage(notification)
        val latestSender = latestMessage?.sender.orEmpty().cleanMetadata()
        val body = firstText(
            latestMessage?.text,
            extras.getCharSequence(Notification.EXTRA_BIG_TEXT),
            extras.getCharSequence(Notification.EXTRA_TEXT),
            extras.getCharSequenceArray(Notification.EXTRA_TEXT_LINES)?.lastOrNull()
        ).cleanPreview()

        if (body.isBlank()) return null
        if (isNoise(app, title, body)) return null

        val explicitlyGroup = Build.VERSION.SDK_INT >= Build.VERSION_CODES.P &&
            extras.getBoolean(Notification.EXTRA_IS_GROUP_CONVERSATION, false)
        val isGroup = explicitlyGroup || (
            !conversationTitle.isNullOrBlank() &&
                latestSender.isNotBlank() &&
                !conversationTitle.equals(latestSender, ignoreCase = true)
            )

        val sender = latestSender.ifBlank { title }.ifBlank { app.displayName }
        val target = when {
            isGroup && !conversationTitle.isNullOrBlank() -> conversationTitle
            title.isNotBlank() -> title
            latestSender.isNotBlank() -> latestSender
            !conversationTitle.isNullOrBlank() -> conversationTitle
            else -> app.displayName
        }
        val replyAction = findReplyHandle(notification, sbn.key)

        return ParsedMessageNotification(
            app = app,
            sender = sender,
            replyTarget = target,
            conversationTitle = conversationTitle,
            preview = body,
            receivedAtMs = sbn.postTime.takeIf { it > 0L } ?: System.currentTimeMillis(),
            isGroupConversation = isGroup,
            notificationKey = sbn.key,
            replyHandle = replyAction
        )
    }

    private fun latestMessagingStyleMessage(notification: Notification): MessagingLine? {
        val bundles = notification.extras
            ?.getParcelableArray(Notification.EXTRA_MESSAGES)
            ?: return null
        return runCatching {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                Notification.MessagingStyle.Message.getMessagesFromBundleArray(bundles)
                    .lastOrNull()
                    ?.let { message -> MessagingLine(message.text, messageSender(message)) }
            } else {
                (bundles.lastOrNull() as? Bundle)?.let { bundle ->
                    MessagingLine(
                        text = bundle.getCharSequence("text"),
                        sender = bundle.getCharSequence("sender")?.toString().orEmpty()
                    )
                }
            }
        }.getOrNull()
    }

    @Suppress("DEPRECATION")
    private fun messageSender(message: Notification.MessagingStyle.Message): String {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            message.senderPerson?.name?.toString().orEmpty()
        } else {
            message.sender?.toString().orEmpty()
        }
    }

    private data class MessagingLine(val text: CharSequence?, val sender: String)

    private fun findReplyHandle(notification: Notification, notificationKey: String): ReplyHandle? {
        val candidates = notification.actions.orEmpty().mapNotNull { action ->
            val pendingIntent = action.actionIntent ?: return@mapNotNull null
            val inputs: List<RemoteInput> = action.remoteInputs
                ?.filter { it.allowFreeFormInput }
                .orEmpty()
            if (inputs.isEmpty()) return@mapNotNull null

            val title = normalizeForMatch(action.title?.toString().orEmpty())
            val semanticReply = Build.VERSION.SDK_INT >= Build.VERSION_CODES.P &&
                action.semanticAction == Notification.Action.SEMANTIC_ACTION_REPLY
            val score = when {
                semanticReply -> 100
                title.contains("reply") || title.contains("respond") -> 80
                else -> 50
            }
            score to ReplyHandle(pendingIntent, inputs, notificationKey)
        }
        return candidates.maxByOrNull { it.first }?.second
    }

    private fun isNoise(app: MessagingApp, title: String, body: String): Boolean {
        val combined = normalizeForMatch("$title $body")
        if (combined.contains("checking for new messages") ||
            combined.contains("backing up messages") ||
            combined == "message sent" ||
            combined == "sending message") return true

        if (title.matches(Regex("\\d+ messages? from \\d+ chats?", RegexOption.IGNORE_CASE))) {
            return true
        }

        if (app == MessagingApp.INSTAGRAM) {
            val socialNoise = listOf(
                "liked your photo",
                "liked your post",
                "liked your comment",
                "liked your message",
                "started following you",
                "mentioned you in a comment",
                "is live now"
            )
            if (socialNoise.any(combined::contains)) return true
        }
        return false
    }

    private fun firstText(vararg values: CharSequence?): String =
        values.firstOrNull { !it.isNullOrBlank() }?.toString().orEmpty()

    private fun String.cleanMetadata(): String = replace(Regex("\\s+"), " ").trim().take(120)

    private fun String.cleanPreview(): String = replace(Regex("[\\u0000-\\u0008\\u000B\\u000C\\u000E-\\u001F]"), " ")
        .replace(Regex("\\s+"), " ")
        .trim()
        .take(MAX_STORED_PREVIEW_CHARS)

    private const val MAX_STORED_PREVIEW_CHARS = 320
}
