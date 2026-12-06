package com.hedremo.jarvisremote.ui.screens.chat

import android.app.Application
import android.net.Uri
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.hedremo.jarvisremote.gemini.GeminiChatClient
import com.hedremo.jarvisremote.security.SecureKeyStore
import com.hedremo.jarvisremote.network.NetworkManager
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

data class ChatMessage(val text: String, val isUser: Boolean, val attachmentLabel: String? = null)

data class ChatUiState(
    val messages: List<ChatMessage> = listOf(
        ChatMessage("Hey love, it's Vesper. Ask me anything — you can attach a photo or file too.", false)
    ),
    val input: String = "",
    val pendingAttachmentName: String? = null,
    val isTyping: Boolean = false,
)

class ChatViewModel(app: Application) : AndroidViewModel(app) {

    private val keyStore = SecureKeyStore(app)
    private val client = GeminiChatClient(apiKeyProvider = { keyStore.getApiKey() })

    private var pendingAttachment: GeminiChatClient.Attachment? = null

    private val _uiState = MutableStateFlow(ChatUiState())
    val uiState: StateFlow<ChatUiState> = _uiState.asStateFlow()

    fun onInputChange(value: String) { _uiState.value = _uiState.value.copy(input = value) }

    /** Called after the user picks a file/image from the system picker. */
    fun attach(uri: Uri) {
        viewModelScope.launch {
            val ctx = getApplication<Application>()
            val (name, mime, bytes) = withContext(Dispatchers.IO) {
                val cr = ctx.contentResolver
                val mime = cr.getType(uri) ?: "application/octet-stream"
                val bytes = cr.openInputStream(uri)?.use { it.readBytes() } ?: ByteArray(0)
                val name = uri.lastPathSegment ?: "attachment"
                Triple(name, mime, bytes)
            }
            if (bytes.isEmpty()) {
                _uiState.value = _uiState.value.copy(pendingAttachmentName = "(couldn't read file)")
                return@launch
            }
            pendingAttachment = GeminiChatClient.Attachment(mime, bytes)
            _uiState.value = _uiState.value.copy(pendingAttachmentName = name)
        }
    }

    fun clearAttachment() {
        pendingAttachment = null
        _uiState.value = _uiState.value.copy(pendingAttachmentName = null)
    }

    fun send(useDesktop: Boolean = false) {
        if (_uiState.value.isTyping) return
        val text = _uiState.value.input.trim()
        val att = pendingAttachment
        if (text.isBlank() && att == null) return

        val attLabel = _uiState.value.pendingAttachmentName
        _uiState.value = _uiState.value.copy(
            messages = _uiState.value.messages + ChatMessage(text, true, attLabel),
            input = "",
            pendingAttachmentName = null,
            isTyping = true
        )
        pendingAttachment = null

        viewModelScope.launch {
            val result = if (useDesktop) NetworkManager.sendChat(text) else client.send(text, att)
            val reply = result.fold(onSuccess = { it }, onFailure = { "Error: ${it.message}" })
            _uiState.value = _uiState.value.copy(
                messages = _uiState.value.messages + ChatMessage(reply, false),
                isTyping = false
            )
        }
    }
}
