package com.hedremo.jarvisremote.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.IBinder
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.util.Log
import androidx.core.app.NotificationCompat
import com.hedremo.jarvisremote.MainActivity
import com.hedremo.jarvisremote.R
import com.hedremo.jarvisremote.network.NetworkManager
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.util.Locale

/**
 * JarvisListenerService
 *
 * Runs as a foreground service so the app keeps listening for wake words
 * even when the screen is off or the app is in the background.
 *
 * Wake words: "activate jarvis", "hey jarvis", "hey vesper"
 * On detection → sends activate signal to vesper.py on laptop.
 *
 * Usage:
 *   Start:  startForegroundService(Intent(this, JarvisListenerService::class.java))
 *   Stop:   stopService(Intent(this, JarvisListenerService::class.java))
 */
class JarvisListenerService : Service() {

    private val TAG = "JarvisListener"
    private val CHANNEL_ID = "jarvis_listener_channel"
    private val NOTIF_ID = 1001

    private var speechRecognizer: SpeechRecognizer? = null
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var isListening = false
    private var restartCount = 0

    private val WAKE_WORDS = listOf(
        "activate jarvis",
        "hey jarvis",
        "hey vesper",
        "wake up jarvis",
        "jarvis wake up",
        "jarvis online"
    )

    // ── Lifecycle ─────────────────────────────────────────────────────────────

    override fun onCreate() {
        super.onCreate()
        createNotificationChannel()
        startForeground(NOTIF_ID, buildNotification("Listening for wake word…"))
        setupSpeechRecognizer()
        startListening()
        Log.i(TAG, "Service started")
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        return START_STICKY   // Restart if killed by system
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        super.onDestroy()
        isListening = false
        speechRecognizer?.destroy()
        speechRecognizer = null
        Log.i(TAG, "Service stopped")
    }

    // ── Speech recognizer ─────────────────────────────────────────────────────

    private fun setupSpeechRecognizer() {
        if (!SpeechRecognizer.isRecognitionAvailable(this)) {
            Log.w(TAG, "Speech recognition not available on this device")
            stopSelf()
            return
        }

        speechRecognizer = SpeechRecognizer.createSpeechRecognizer(this).apply {
            setRecognitionListener(object : RecognitionListener {
                override fun onResults(results: android.os.Bundle?) {
                    val matches = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    val heard   = matches?.firstOrNull()?.lowercase(Locale.getDefault()) ?: ""
                    Log.d(TAG, "Heard: $heard")

                    if (WAKE_WORDS.any { heard.contains(it) }) {
                        onWakeWordDetected(heard)
                    }

                    // Always restart listening
                    isListening = false
                    scheduleRestart(300)
                }

                override fun onError(error: Int) {
                    isListening = false
                    val delay = when (error) {
                        SpeechRecognizer.ERROR_RECOGNIZER_BUSY -> 2000L
                        SpeechRecognizer.ERROR_NETWORK,
                        SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> 5000L
                        else -> 1000L
                    }
                    scheduleRestart(delay)
                }

                override fun onReadyForSpeech(params: android.os.Bundle?) {}
                override fun onBeginningOfSpeech() {}
                override fun onRmsChanged(rmsdB: Float) {}
                override fun onBufferReceived(buffer: ByteArray?) {}
                override fun onEndOfSpeech() {}
                override fun onPartialResults(partialResults: android.os.Bundle?) {}
                override fun onEvent(eventType: Int, params: android.os.Bundle?) {}
            })
        }
    }

    private fun startListening() {
        if (isListening) return
        isListening = true
        restartCount++

        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, Locale.getDefault())
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 3)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, 2000L)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_POSSIBLY_COMPLETE_SILENCE_LENGTH_MILLIS, 2000L)
        }

        try {
            speechRecognizer?.startListening(intent)
        } catch (e: Exception) {
            isListening = false
            Log.e(TAG, "startListening error: ${e.message}")
            scheduleRestart(2000)
        }
    }

    private fun scheduleRestart(delayMs: Long) {
        scope.launch {
            delay(delayMs)
            if (!isListening) startListening()
        }
    }

    // ── Wake word action ──────────────────────────────────────────────────────

    private fun onWakeWordDetected(phrase: String) {
        Log.i(TAG, "WAKE WORD DETECTED: $phrase")
        updateNotification("Wake word detected! Activating JARVIS…")

        scope.launch(Dispatchers.IO) {
            val result = NetworkManager.activateJarvis()
            result.fold(
                onSuccess = { reply ->
                    Log.i(TAG, "JARVIS activated: $reply")
                    updateNotification("JARVIS online — $reply")
                },
                onFailure = { err ->
                    Log.w(TAG, "Activation failed: ${err.message}")
                    updateNotification("Listening for wake word… (not connected)")
                }
            )
        }
    }

    // ── Notification ──────────────────────────────────────────────────────────

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(
                CHANNEL_ID,
                "JARVIS Listener",
                NotificationManager.IMPORTANCE_LOW
            ).apply {
                description = "Background wake-word listener for JARVIS Remote"
                setShowBadge(false)
            }
            val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            manager.createNotificationChannel(channel)
        }
    }

    private fun buildNotification(text: String): Notification {
        val intent = Intent(this, MainActivity::class.java)
        val pendingIntent = PendingIntent.getActivity(
            this, 0, intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle("JARVIS Remote")
            .setContentText(text)
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setContentIntent(pendingIntent)
            .setOngoing(true)
            .setSilent(true)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .build()
    }

    private fun updateNotification(text: String) {
        val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        manager.notify(NOTIF_ID, buildNotification(text))
    }
}