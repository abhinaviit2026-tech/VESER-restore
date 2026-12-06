package com.hedremo.jarvisremote.model

import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Represents a single command sent to JARVIS and its reply.
 * Used for the command history log in the UI.
 */
data class Command(
    val id: Long = System.currentTimeMillis(),
    val text: String,
    val reply: String = "",
    val source: Source = Source.BUTTON,
    val timestamp: Long = System.currentTimeMillis(),
    val success: Boolean = true
) {
    enum class Source { VOICE, BUTTON, TEXT_INPUT }

    val formattedTime: String
        get() = SimpleDateFormat("HH:mm:ss", Locale.getDefault()).format(Date(timestamp))

    val shortText: String
        get() = if (text.length > 40) text.take(40) + "…" else text
}