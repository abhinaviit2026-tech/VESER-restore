package com.hedremo.jarvisremote.ui.screens.settings

import android.app.Application
import android.content.Intent
import androidx.core.content.ContextCompat
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.hedremo.jarvisremote.model.AssistantPreferences
import com.hedremo.jarvisremote.notifications.NotificationInbox
import com.hedremo.jarvisremote.security.SecureKeyStore
import com.hedremo.jarvisremote.service.VesperService
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

data class SettingsUiState(
    val apiKeyInput: String = "",
    val hasKey: Boolean = false,
    val ytKeyInput: String = "",
    val hasYtKey: Boolean = false,
    val mapsKeyInput: String = "",
    val hasMapsKey: Boolean = false,
    val pocketModeEnabled: Boolean = false,
    val stealthInboxEnabled: Boolean = false,
    val notificationAccessGranted: Boolean = false,
    val status: String? = null,
)

class SettingsViewModel(app: Application) : AndroidViewModel(app) {

    private val keyStore = SecureKeyStore(app)
    private val assistantPrefs = AssistantPreferences(app)
    private val notificationInbox = NotificationInbox.get(app)
    private val _uiState = MutableStateFlow(SettingsUiState())
    val uiState: StateFlow<SettingsUiState> = _uiState.asStateFlow()

    init {
        val inboxStatus = notificationInbox.status()
        _uiState.value = _uiState.value.copy(
            pocketModeEnabled = assistantPrefs.pocketModeEnabled,
            stealthInboxEnabled = inboxStatus.stealthInboxEnabled,
            notificationAccessGranted = inboxStatus.notificationAccessGranted
        )
        viewModelScope.launch {
            _uiState.value = _uiState.value.copy(
                hasKey = keyStore.hasApiKey(),
                hasYtKey = keyStore.getYouTubeKey() != null,
                hasMapsKey = keyStore.hasMapsKey()
            )
        }
    }

    fun onKeyInputChange(value: String) { _uiState.value = _uiState.value.copy(apiKeyInput = value) }
    fun onYtKeyInputChange(value: String) { _uiState.value = _uiState.value.copy(ytKeyInput = value) }
    fun onMapsKeyInputChange(value: String) { _uiState.value = _uiState.value.copy(mapsKeyInput = value) }

    fun setPocketMode(enabled: Boolean) {
        assistantPrefs.pocketModeEnabled = enabled
        _uiState.value = _uiState.value.copy(
            pocketModeEnabled = enabled,
            status = if (enabled) "Pocket Mode started. Keep the Vesper notification active."
                     else "Pocket Mode stopped."
        )
        val app = getApplication<Application>()
        val intent = Intent(app, VesperService::class.java).setAction(
            if (enabled) VesperService.ACTION_START else VesperService.ACTION_STOP
        )
        if (enabled) ContextCompat.startForegroundService(app, intent)
        else app.stopService(Intent(app, VesperService::class.java))
    }

    fun setStealthInbox(enabled: Boolean) {
        val inboxStatus = notificationInbox.setStealthInboxEnabled(enabled)
        _uiState.value = _uiState.value.copy(
            stealthInboxEnabled = inboxStatus.stealthInboxEnabled,
            notificationAccessGranted = inboxStatus.notificationAccessGranted,
            status = if (!inboxStatus.notificationAccessGranted) {
                "Stealth Inbox saved, but Notification Access still needs to be enabled."
            } else if (enabled) {
                "Stealth Inbox enabled. Supported message notifications will be captured and dismissed."
            } else {
                "Stealth Inbox disabled. Messaging notifications will remain visible."
            }
        )
    }

    fun saveKey() {
        val key = _uiState.value.apiKeyInput.trim()
        if (key.isBlank()) {
            _uiState.value = _uiState.value.copy(status = "Enter a key first.")
            return
        }
        viewModelScope.launch {
            keyStore.saveApiKey(key)
            _uiState.value = _uiState.value.copy(apiKeyInput = "", hasKey = true, status = "Gemini key saved securely.")
        }
    }

    fun saveYtKey() {
        val key = _uiState.value.ytKeyInput.trim()
        if (key.isBlank()) {
            _uiState.value = _uiState.value.copy(status = "Enter a YouTube key first.")
            return
        }
        viewModelScope.launch {
            keyStore.saveYouTubeKey(key)
            _uiState.value = _uiState.value.copy(ytKeyInput = "", hasYtKey = true, status = "YouTube key saved securely.")
        }
    }

    fun saveMapsKey() {
        val key = _uiState.value.mapsKeyInput.trim()
        if (key.isBlank()) {
            _uiState.value = _uiState.value.copy(status = "Enter a Google Maps Platform key first.")
            return
        }
        viewModelScope.launch {
            keyStore.saveMapsKey(key)
            _uiState.value = _uiState.value.copy(
                mapsKeyInput = "",
                hasMapsKey = true,
                status = "Maps/Places key saved securely."
            )
        }
    }

    fun clearKey() {
        viewModelScope.launch {
            keyStore.clearApiKey()
            _uiState.value = _uiState.value.copy(hasKey = false, status = "Gemini key removed.")
        }
    }

    fun clearMapsKey() {
        viewModelScope.launch {
            keyStore.clearMapsKey()
            _uiState.value = _uiState.value.copy(hasMapsKey = false, status = "Maps/Places key removed.")
        }
    }
}
