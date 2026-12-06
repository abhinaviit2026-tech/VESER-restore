package com.hedremo.jarvisremote.voice

import android.content.Context
import android.speech.tts.TextToSpeech
import java.util.Locale

/**
 * Lightweight TTS wrapper so Vesper can speak announcements ("WhatsApp from Mom: …") without
 * needing a live Gemini session open. Lazily initializes and queues text until ready.
 */
class Announcer(context: Context) : TextToSpeech.OnInitListener {

    private val tts = TextToSpeech(context.applicationContext, this)
    private var ready = false
    private val pending = mutableListOf<String>()

    override fun onInit(status: Int) {
        if (status == TextToSpeech.SUCCESS) {
            tts.language = Locale.getDefault()
            ready = true
            synchronized(pending) {
                pending.forEach { speakNow(it) }
                pending.clear()
            }
        }
    }

    fun speak(text: String) {
        if (text.isBlank()) return
        if (ready) speakNow(text)
        else synchronized(pending) { pending.add(text) }
    }

    private fun speakNow(text: String) {
        tts.speak(text, TextToSpeech.QUEUE_ADD, null, text.hashCode().toString())
    }

    fun shutdown() {
        runCatching { tts.stop(); tts.shutdown() }
    }
}
