package com.hedremo.jarvisremote.ui.screens.apps

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.hedremo.jarvisremote.network.NetworkManager
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

data class PcAppItem(val name: String, val emoji: String, val command: String)

val pcApps = listOf(
    PcAppItem("VS Code", "⌨", "vs code"),
    PcAppItem("Chrome", "🌐", "chrome"),
    PcAppItem("YouTube", "▶", "youtube"),
    PcAppItem("Spotify", "🎵", "spotify"),
    PcAppItem("WhatsApp", "💬", "whatsapp"),
    PcAppItem("Discord", "🎮", "discord"),
    PcAppItem("Notepad", "📝", "notepad"),
    PcAppItem("File Explorer", "📂", "file explorer"),
    PcAppItem("Calculator", "🧮", "calculator"),
    PcAppItem("TradingView", "📈", "tradingview"),
    PcAppItem("GitHub", "🐙", "github"),
    PcAppItem("Gemini", "✨", "gemini"),
    PcAppItem("Claude", "🤖", "claude"),
    PcAppItem("ChatGPT", "💡", "chatgpt"),
    PcAppItem("Terminal", "⚡", "terminal"),
    PcAppItem("Task Manager", "📊", "task manager"),
    PcAppItem("Settings", "⚙", "settings"),
    PcAppItem("Paint", "🎨", "paint"),
    PcAppItem("Outlook", "📧", "outlook"),
    PcAppItem("Teams", "👥", "teams"),
    PcAppItem("Zoom", "📹", "zoom"),
    PcAppItem("VLC", "🎬", "vlc"),
    PcAppItem("Snipping", "✂", "snipping tool"),
    PcAppItem("PowerShell", "💻", "powershell"),
)

data class AppsUiState(
    val openMode: Boolean = true,
    val search: String = "",
    val lastResult: String? = null,
)

class AppsViewModel : ViewModel() {
    private val _uiState = MutableStateFlow(AppsUiState())
    val uiState: StateFlow<AppsUiState> = _uiState.asStateFlow()

    fun setOpenMode(open: Boolean) {
        _uiState.value = _uiState.value.copy(openMode = open)
    }

    fun onSearchChange(value: String) {
        _uiState.value = _uiState.value.copy(search = value)
    }

    fun sendAppCommand(appCommand: String) {
        val action = if (_uiState.value.openMode) "open" else "close"
        sendCommand("$action $appCommand")
    }

    fun sendSearch() {
        val query = _uiState.value.search.trim()
        if (query.isEmpty()) return
        sendAppCommand(query)
    }

    private fun sendCommand(command: String) {
        viewModelScope.launch {
            val result = NetworkManager.sendCommand(command)
            _uiState.value = _uiState.value.copy(
                lastResult = result.fold(onSuccess = { it }, onFailure = { "Error: ${it.message}" })
            )
        }
    }
}
