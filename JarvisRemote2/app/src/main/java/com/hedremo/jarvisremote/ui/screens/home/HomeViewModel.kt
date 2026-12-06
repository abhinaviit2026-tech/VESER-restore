package com.hedremo.jarvisremote.ui.screens.home

import com.hedremo.jarvisremote.model.ConnectionConfig
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.hedremo.jarvisremote.CommandStore
import com.hedremo.jarvisremote.model.Command
import com.hedremo.jarvisremote.model.PreferencesManager
import com.hedremo.jarvisremote.network.NetworkManager
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch

data class HomeUiState(
    val serverAddress: String = "192.168.1.100:5000",
    val authToken: String = "",
    val mode: NetworkManager.Mode = NetworkManager.Mode.WIFI,
    val connected: Boolean = false,
    val connecting: Boolean = false,
    val jarvisResponse: String = "System standing by, Sir.",
)

class HomeViewModel(private val prefs: PreferencesManager) : ViewModel() {

    private val _uiState = MutableStateFlow(HomeUiState())
    val uiState: StateFlow<HomeUiState> = _uiState.asStateFlow()

    init {
        viewModelScope.launch {
            prefs.configFlow.collect { config ->
                _uiState.value = _uiState.value.copy(
                    serverAddress = if (config.mode == ConnectionConfig.Mode.REMOTE && config.remoteUrl.isNotBlank())
                        config.remoteUrl else config.address,
                    authToken = config.authToken,
                    mode = if (config.mode.name == "REMOTE") NetworkManager.Mode.REMOTE else NetworkManager.Mode.WIFI
                )
                NetworkManager.applyConnection(config)
                if (config.autoConnect && config.authToken.isNotBlank()) NetworkManager.ping()
            }
        }
        NetworkManager.onJarvisReply = { reply -> _uiState.value = _uiState.value.copy(jarvisResponse = reply) }
        NetworkManager.onConnectionChange = { connected -> _uiState.value = _uiState.value.copy(connected = connected) }
    }

    fun onAddressChange(value: String) {
        _uiState.value = _uiState.value.copy(serverAddress = value)
    }

    fun onTokenChange(value: String) {
        _uiState.value = _uiState.value.copy(authToken = value)
    }

    fun onModeChange(mode: NetworkManager.Mode) {
        _uiState.value = _uiState.value.copy(mode = mode)
    }

    fun connect(address: String = _uiState.value.serverAddress) {
        val state = _uiState.value
        _uiState.value = state.copy(connecting = true)
        viewModelScope.launch {
            val saved = prefs.configFlow.first()
            val remote = state.mode == NetworkManager.Mode.REMOTE
            val updated = saved.copy(
                address = if (remote) saved.address else address.trim(),
                remoteUrl = if (remote) address.trim() else saved.remoteUrl,
                mode = if (remote) ConnectionConfig.Mode.REMOTE else ConnectionConfig.Mode.WIFI,
                authToken = state.authToken.trim(),
                autoConnect = true,
            )
            NetworkManager.applyConnection(updated)
            prefs.save(updated)
            val alive = NetworkManager.ping()
            _uiState.value = _uiState.value.copy(
                connecting = false,
                connected = alive,
                jarvisResponse = when {
                    alive -> "Connected to JARVIS at $address, Sir."
                    NetworkManager.lastAuthRejected -> "Reached $address but the access token was rejected.\n→ Check the token in Settings matches the PC server (JARVIS_TOKEN)."
                    else -> "Cannot reach $address.\n→ Is jarvis_server.py running?\n→ Tailscale up on both devices?\n→ Firewall off?"
                }
            )
        }
    }

    fun sendCommand(command: String) {
        if (!NetworkManager.isConnected) {
            _uiState.value = _uiState.value.copy(jarvisResponse = "Not connected, Sir. Tap CONNECT first.")
            return
        }
        _uiState.value = _uiState.value.copy(jarvisResponse = "Sending: $command…")
        viewModelScope.launch {
            val result = NetworkManager.sendCommand(command)
            result.fold(
                onSuccess = { reply ->
                    _uiState.value = _uiState.value.copy(jarvisResponse = reply)
                    CommandStore.add(Command(text = command, reply = reply, source = Command.Source.BUTTON))
                },
                onFailure = { err -> _uiState.value = _uiState.value.copy(jarvisResponse = "Error: ${err.message}") }
            )
        }
    }
}
