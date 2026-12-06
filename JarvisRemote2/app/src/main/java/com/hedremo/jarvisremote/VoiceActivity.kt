package com.hedremo.jarvisremote

import android.animation.ObjectAnimator
import android.animation.ValueAnimator
import android.content.Intent
import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.view.animation.DecelerateInterpolator
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.hedremo.jarvisremote.databinding.ActivityVoiceBinding
import com.hedremo.jarvisremote.network.NetworkManager
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.util.Locale

/**
 * VoiceActivity
 *
 * Listens for:
 *   - "Activate JARVIS" / "Hey JARVIS" → sends activate signal to vesper.py
 *   - Any other command → sent directly as a text command
 *
 * Uses Android's built-in SpeechRecognizer (no API key needed).
 */
class VoiceActivity : AppCompatActivity() {

    private lateinit var binding: ActivityVoiceBinding
    private var speechRecognizer: SpeechRecognizer? = null
    private var isListening = false
    private var orbAnimator: ValueAnimator? = null
    private var autoRestartJob: Job? = null

    // Wake words that trigger JARVIS activation on laptop
    private val WAKE_WORDS = listOf(
        "activate jarvis", "hey jarvis", "hey vesper",
        "wake up jarvis", "wake up vesper", "activate",
        "jarvis online", "jarvis wake up"
    )

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityVoiceBinding.inflate(layoutInflater)
        setContentView(binding.root)

        setupUI()
        setupSpeechRecognizer()
        startOrbIdleAnimation()
    }

    // ── UI setup ──────────────────────────────────────────────────────────────

    private fun setupUI() {
        binding.btnBack.setOnClickListener { finish() }

        // Tap orb → start listening
        binding.frameOrb.setOnClickListener { toggleListening() }

        // Manual text command
        binding.tilManualCommand.setEndIconOnClickListener {
            val text = binding.etManualCommand.text?.toString()?.trim() ?: ""
            if (text.isNotEmpty()) {
                processCommand(text)
                binding.etManualCommand.setText("")
            }
        }
        binding.btnInstagramStart.setOnClickListener {
            val contact = binding.etManualCommand.text?.toString()?.trim().orEmpty()
            val username = Regex("^@?[A-Za-z0-9._]+$").takeIf { it.matches(contact) }
                ?.let { " @${contact.removePrefix("@")}" }.orEmpty()
            processCommand("start instagram agent$username")
        }
        binding.btnInstagramStatus.setOnClickListener { processCommand("instagram agent status") }
        binding.btnInstagramStop.setOnClickListener { processCommand("stop instagram agent") }

        // Observe replies
        NetworkManager.onJarvisReply = { reply ->
            runOnUiThread {
                binding.tvReply.text = reply
                stopListeningAnimation()
            }
        }
    }

    // ── Speech recognizer ─────────────────────────────────────────────────────

    private fun setupSpeechRecognizer() {
        if (!SpeechRecognizer.isRecognitionAvailable(this)) {
            binding.tvOrbStatus.text = "Speech recognition unavailable"
            return
        }

        speechRecognizer = SpeechRecognizer.createSpeechRecognizer(this).apply {
            setRecognitionListener(object : RecognitionListener {
                override fun onReadyForSpeech(params: Bundle?) {
                    binding.tvOrbStatus.text = "Listening…"
                }

                override fun onBeginningOfSpeech() {
                    startListeningAnimation()
                }

                override fun onRmsChanged(rmsdB: Float) {
                    // Scale orb with voice volume
                    val scale = 1f + (rmsdB.coerceIn(0f, 10f) / 10f) * 0.3f
                    binding.orbCore.scaleX = scale
                    binding.orbCore.scaleY = scale
                }

                override fun onEndOfSpeech() {
                    binding.tvOrbStatus.text = "Processing…"
                }

                override fun onResults(results: Bundle?) {
                    val matches = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    val heard = matches?.firstOrNull() ?: ""
                    onSpeechResult(heard)
                }

                override fun onError(error: Int) {
                    val msg = speechErrorToString(error)
                    if (error != SpeechRecognizer.ERROR_NO_MATCH) {
                        binding.tvOrbStatus.text = "Tap to speak"
                    }
                    isListening = false
                    stopListeningAnimation()
                    // Auto restart after error if it's a network/timeout issue
                    if (error == SpeechRecognizer.ERROR_NETWORK_TIMEOUT ||
                        error == SpeechRecognizer.ERROR_SPEECH_TIMEOUT) {
                        autoRestartListening()
                    }
                }

                override fun onBufferReceived(buffer: ByteArray?) {}
                override fun onPartialResults(partialResults: Bundle?) {
                    val partial = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull() ?: ""
                    if (partial.isNotEmpty()) binding.tvTranscript.text = partial
                }
                override fun onEvent(eventType: Int, params: Bundle?) {}
            })
        }
    }

    // ── Voice result handler ──────────────────────────────────────────────────

    private fun onSpeechResult(heard: String) {
        isListening = false
        binding.tvTranscript.text = "\"$heard\""
        binding.tvOrbStatus.text = "Tap to speak"

        if (heard.isBlank()) {
            stopListeningAnimation()
            return
        }

        processCommand(heard)
    }

    private fun processCommand(command: String) {
        val cleaned = command.trim().replace(Regex("^(?:hey|okay|ok)\\s+vesper[,!]?\\s*", RegexOption.IGNORE_CASE), "")
        val lower = cleaned.lowercase(Locale.getDefault())
        binding.tvReply.text = "Processing: $command…"

        lifecycleScope.launch {
            val result = if (WAKE_WORDS.any { lower == it } || cleaned.isBlank()) {
                // Wake word → activate vesper on laptop
                NetworkManager.activateJarvis()
            } else {
                // Direct command
                NetworkManager.sendCommand(cleaned)
            }

            runOnUiThread {
                result.fold(
                    onSuccess = { reply -> binding.tvReply.text = reply },
                    onFailure = { err ->
                        binding.tvReply.text = "Error: ${err.message}\n\nAre you connected?"
                    }
                )
                stopListeningAnimation()
            }
        }
    }

    // ── Listening control ─────────────────────────────────────────────────────

    private fun toggleListening() {
        if (isListening) {
            stopListening()
        } else {
            startListening()
        }
    }

    private fun startListening() {
        if (!SpeechRecognizer.isRecognitionAvailable(this)) return
        isListening = true

        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, Locale.getDefault())
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, 2000L)
        }

        speechRecognizer?.startListening(intent)
        startListeningAnimation()
    }

    private fun stopListening() {
        isListening = false
        speechRecognizer?.stopListening()
        stopListeningAnimation()
        binding.tvOrbStatus.text = "Tap to speak"
    }

    private fun autoRestartListening() {
        autoRestartJob?.cancel()
        autoRestartJob = lifecycleScope.launch {
            delay(1500)
            if (!isListening) startListening()
        }
    }

    // ── Animations ────────────────────────────────────────────────────────────

    private fun startOrbIdleAnimation() {
        orbAnimator = ValueAnimator.ofFloat(0.95f, 1.05f).apply {
            duration = 2000
            repeatCount = ValueAnimator.INFINITE
            repeatMode = ValueAnimator.REVERSE
            addUpdateListener { anim ->
                val v = anim.animatedValue as Float
                binding.orbRing1.scaleX = v; binding.orbRing1.scaleY = v
                binding.orbRing2.scaleX = v * 0.97f; binding.orbRing2.scaleY = v * 0.97f
            }
            start()
        }
    }

    private fun startListeningAnimation() {
        orbAnimator?.cancel()
        orbAnimator = ValueAnimator.ofFloat(0f, 1f, 0f).apply {
            duration = 800
            repeatCount = ValueAnimator.INFINITE
            interpolator = DecelerateInterpolator()
            addUpdateListener { anim ->
                val v = anim.animatedValue as Float
                binding.orbRing3.alpha = v * 0.5f
                binding.orbRing2.alpha = v * 0.7f
                binding.orbRing1.alpha = v
                val scale = 1f + v * 0.15f
                binding.orbCore.scaleX = scale; binding.orbCore.scaleY = scale
            }
            start()
        }
    }

    private fun stopListeningAnimation() {
        orbAnimator?.cancel()
        binding.orbCore.scaleX = 1f; binding.orbCore.scaleY = 1f
        binding.orbRing1.alpha = 0.4f; binding.orbRing2.alpha = 0.2f; binding.orbRing3.alpha = 0.1f
        startOrbIdleAnimation()
    }

    private fun speechErrorToString(error: Int) = when (error) {
        SpeechRecognizer.ERROR_AUDIO -> "Audio error"
        SpeechRecognizer.ERROR_CLIENT -> "Client error"
        SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "Missing mic permission"
        SpeechRecognizer.ERROR_NETWORK -> "Network error"
        SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> "Timeout"
        SpeechRecognizer.ERROR_NO_MATCH -> "No match"
        SpeechRecognizer.ERROR_RECOGNIZER_BUSY -> "Recognizer busy"
        SpeechRecognizer.ERROR_SERVER -> "Server error"
        SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> "Speech timeout"
        else -> "Unknown error"
    }

    override fun onDestroy() {
        super.onDestroy()
        speechRecognizer?.destroy()
        orbAnimator?.cancel()
        autoRestartJob?.cancel()
    }
}
