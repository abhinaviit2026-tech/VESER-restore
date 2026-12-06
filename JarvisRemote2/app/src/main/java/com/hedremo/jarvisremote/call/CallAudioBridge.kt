package com.hedremo.jarvisremote.call

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.AutomaticGainControl
import android.media.audiofx.NoiseSuppressor
import android.util.Log
import kotlinx.coroutines.*
import java.util.concurrent.atomic.AtomicBoolean

enum class AudioRoute {
    ANDROID_NATIVE,
    BLUETOOTH_SCO,
    WIRED_HEADSET,
    USB_AUDIO,
    EXTERNAL_HARDWARE
}

interface CallAudioBridge {
    fun isAvailable(): Boolean
    fun availableRoutes(): List<AudioRoute>
    fun connect(route: AudioRoute? = null): Boolean
    fun disconnect()
    fun startCapture(onAudio: (ByteArray) -> Unit)
    fun stopCapture()
    fun startPlayback(): Boolean
    fun stopPlayback()
    fun writeAudio(pcm16: ByteArray)
}

class AndroidNativeCallAudioBridge : CallAudioBridge {
    private val TAG = "AndroidNativeCallAudioBridge"
    private val sampleRate = 16000
    private val channelConfigIn = AudioFormat.CHANNEL_IN_MONO
    private val channelConfigOut = AudioFormat.CHANNEL_OUT_MONO
    private val audioFormat = AudioFormat.ENCODING_PCM_16BIT
    
    private var audioRecord: AudioRecord? = null
    private var audioTrack: AudioTrack? = null
    
    private var aec: AcousticEchoCanceler? = null
    private var ns: NoiseSuppressor? = null
    private var agc: AutomaticGainControl? = null
    
    private var captureJob: Job? = null
    private val isCapturing = AtomicBoolean(false)
    private val isPlaying = AtomicBoolean(false)
    private val scope = CoroutineScope(Dispatchers.IO + SupervisorJob())

    override fun isAvailable(): Boolean = true

    override fun availableRoutes(): List<AudioRoute> {
        return listOf(AudioRoute.ANDROID_NATIVE, AudioRoute.BLUETOOTH_SCO, AudioRoute.WIRED_HEADSET)
    }

    override fun connect(route: AudioRoute?): Boolean {
        return true
    }

    override fun disconnect() {
        stopCapture()
        stopPlayback()
    }

    @SuppressLint("MissingPermission")
    override fun startCapture(onAudio: (ByteArray) -> Unit) {
        if (isCapturing.getAndSet(true)) return

        val minBufferSize = AudioRecord.getMinBufferSize(sampleRate, channelConfigIn, audioFormat)
        val bufferSize = minBufferSize.coerceAtLeast(1024)

        try {
            audioRecord = AudioRecord(
                MediaRecorder.AudioSource.VOICE_COMMUNICATION,
                sampleRate,
                channelConfigIn,
                audioFormat,
                bufferSize
            )

            audioRecord?.let { record ->
                if (AcousticEchoCanceler.isAvailable()) {
                    aec = AcousticEchoCanceler.create(record.audioSessionId)?.apply { enabled = true }
                }
                if (NoiseSuppressor.isAvailable()) {
                    ns = NoiseSuppressor.create(record.audioSessionId)?.apply { enabled = true }
                }
                if (AutomaticGainControl.isAvailable()) {
                    agc = AutomaticGainControl.create(record.audioSessionId)?.apply { enabled = true }
                }

                record.startRecording()
                
                captureJob = scope.launch {
                    val buffer = ByteArray(1024)
                    while (isCapturing.get() && isActive) {
                        val read = record.read(buffer, 0, buffer.size)
                        if (read > 0) {
                            val chunk = buffer.copyOf(read)
                            onAudio(chunk)
                        }
                    }
                }
            }
        } catch (e: Exception) {
            Log.e(TAG, "Failed to start capture", e)
            isCapturing.set(false)
        }
    }

    override fun stopCapture() {
        if (!isCapturing.getAndSet(false)) return
        
        captureJob?.cancel()
        captureJob = null
        
        try {
            audioRecord?.stop()
            audioRecord?.release()
        } catch (e: Exception) {
            Log.e(TAG, "Error stopping capture", e)
        }
        audioRecord = null
        
        aec?.release()
        aec = null
        ns?.release()
        ns = null
        agc?.release()
        agc = null
    }

    override fun startPlayback(): Boolean {
        if (isPlaying.getAndSet(true)) return true

        val minBufferSize = AudioTrack.getMinBufferSize(sampleRate, channelConfigOut, audioFormat)
        val bufferSize = minBufferSize.coerceAtLeast(1024)

        try {
            audioTrack = AudioTrack.Builder()
                .setAudioAttributes(
                    android.media.AudioAttributes.Builder()
                        .setUsage(android.media.AudioAttributes.USAGE_VOICE_COMMUNICATION)
                        .setContentType(android.media.AudioAttributes.CONTENT_TYPE_SPEECH)
                        .build()
                )
                .setAudioFormat(
                    AudioFormat.Builder()
                        .setSampleRate(sampleRate)
                        .setEncoding(audioFormat)
                        .setChannelMask(channelConfigOut)
                        .build()
                )
                .setBufferSizeInBytes(bufferSize)
                .setTransferMode(AudioTrack.MODE_STREAM)
                .build()
            
            audioTrack?.play()
            return true
        } catch (e: Exception) {
            Log.e(TAG, "Failed to start playback", e)
            isPlaying.set(false)
            return false
        }
    }

    override fun stopPlayback() {
        if (!isPlaying.getAndSet(false)) return
        
        try {
            audioTrack?.stop()
            audioTrack?.release()
        } catch (e: Exception) {
            Log.e(TAG, "Error stopping playback", e)
        }
        audioTrack = null
    }

    override fun writeAudio(pcm16: ByteArray) {
        if (isPlaying.get()) {
            audioTrack?.write(pcm16, 0, pcm16.size)
        }
    }
}

class HardwareFallbackBridge : CallAudioBridge {
    override fun isAvailable(): Boolean = false
    override fun availableRoutes(): List<AudioRoute> = emptyList()
    override fun connect(route: AudioRoute?): Boolean = false
    override fun disconnect() {}
    override fun startCapture(onAudio: (ByteArray) -> Unit) {}
    override fun stopCapture() {}
    override fun startPlayback(): Boolean = false
    override fun stopPlayback() {}
    override fun writeAudio(pcm16: ByteArray) {}
}
