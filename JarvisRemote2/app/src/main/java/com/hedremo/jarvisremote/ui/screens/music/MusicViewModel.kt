package com.hedremo.jarvisremote.ui.screens.music

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.hedremo.jarvisremote.network.NetworkManager
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

val moods = listOf("happy", "sad", "energetic", "chill", "angry", "party", "motivated", "focused")

data class MusicUiState(
    val songQuery: String = "",
    val volume: Float = 50f,
    val lastResult: String? = null,
)

class MusicViewModel : ViewModel() {
    private val _uiState = MutableStateFlow(MusicUiState())
    val uiState: StateFlow<MusicUiState> = _uiState.asStateFlow()

    fun onSongQueryChange(value: String) {
        _uiState.value = _uiState.value.copy(songQuery = value)
    }

    fun onVolumeChange(value: Float) {
        _uiState.value = _uiState.value.copy(volume = value)
        sendCommand("set volume to ${value.toInt()}")
    }

    fun playSong() {
        val song = _uiState.value.songQuery.trim()
        if (song.isEmpty()) return
        sendCommand("play $song")
    }

    fun playPause() = sendCommand("pause")
    fun next() = sendCommand("next")
    fun previous() = sendCommand("previous")
    fun selectMood(mood: String) = sendCommand("I am feeling $mood")

    private fun sendCommand(command: String) {
        viewModelScope.launch {
            val result = NetworkManager.sendCommand(command)
            _uiState.value = _uiState.value.copy(
                lastResult = result.fold(onSuccess = { it }, onFailure = { "Error: ${it.message}" })
            )
        }
    }
}
