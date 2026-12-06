package com.hedremo.jarvisremote

import android.os.Bundle
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.hedremo.jarvisremote.databinding.ActivityMusicBinding
import com.hedremo.jarvisremote.network.NetworkManager
import kotlinx.coroutines.launch

class MusicActivity : AppCompatActivity() {

    private lateinit var binding: ActivityMusicBinding

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityMusicBinding.inflate(layoutInflater)
        setContentView(binding.root)

        binding.btnBack.setOnClickListener { finish() }

        setupPlayButton()
        setupPlaybackControls()
        setupMoodChips()
        setupVolumeSlider()
    }

    private fun setupPlayButton() {
        binding.btnPlaySong.setOnClickListener {
            val song = binding.etSongSearch.text?.toString()?.trim() ?: ""
            if (song.isEmpty()) {
                Toast.makeText(this, "Enter a song name", Toast.LENGTH_SHORT).show()
                return@setOnClickListener
            }
            sendCommand("play $song")
        }
    }

    private fun setupPlaybackControls() {
        binding.btnPlayPause.setOnClickListener { sendCommand("pause") }
        binding.btnNext.setOnClickListener     { sendCommand("next") }
        binding.btnPrev.setOnClickListener     { sendCommand("previous") }
    }

    private fun setupMoodChips() {
        val moodMap = mapOf(
            binding.chipHappy     to "happy",
            binding.chipSad       to "sad",
            binding.chipEnergetic to "energetic",
            binding.chipChill     to "chill",
            binding.chipAngry     to "angry",
            binding.chipParty     to "party",
            binding.chipMotivated to "motivated",
            binding.chipFocused   to "focused"
        )

        moodMap.forEach { (chip, mood) ->
            chip.setOnClickListener {
                sendCommand("I am feeling $mood")
            }
        }
    }

    private fun setupVolumeSlider() {
        binding.sliderVolume.addOnChangeListener { _, value, fromUser ->
            if (fromUser) {
                sendCommand("set volume to ${value.toInt()}")
            }
        }
    }

    private fun sendCommand(command: String) {
        lifecycleScope.launch {
            val result = NetworkManager.sendCommand(command)
            runOnUiThread {
                result.fold(
                    onSuccess = { Toast.makeText(this@MusicActivity, it.toString(), Toast.LENGTH_SHORT).show() },
                    onFailure = { Toast.makeText(this@MusicActivity, "Error: ${it.message}", Toast.LENGTH_SHORT).show() }
                )
            }
        }
    }
}