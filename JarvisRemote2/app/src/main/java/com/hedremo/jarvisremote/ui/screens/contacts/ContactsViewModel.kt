package com.hedremo.jarvisremote.ui.screens.contacts

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.hedremo.jarvisremote.phone.ContactBook
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

data class ContactsUiState(
    val contacts: List<ContactBook.Contact> = emptyList(),
    val nameInput: String = "",
    val numberInput: String = "",
    val status: String? = null,
)

class ContactsViewModel(app: Application) : AndroidViewModel(app) {

    private val book = ContactBook(app)
    private val _uiState = MutableStateFlow(ContactsUiState())
    val uiState: StateFlow<ContactsUiState> = _uiState.asStateFlow()

    init { refresh() }

    private fun refresh() {
        viewModelScope.launch {
            _uiState.value = _uiState.value.copy(contacts = book.all())
        }
    }

    fun onNameChange(v: String) { _uiState.value = _uiState.value.copy(nameInput = v) }
    fun onNumberChange(v: String) { _uiState.value = _uiState.value.copy(numberInput = v) }

    fun save() {
        val name = _uiState.value.nameInput.trim()
        val number = _uiState.value.numberInput.trim()
        if (name.isBlank() || number.isBlank()) {
            _uiState.value = _uiState.value.copy(status = "Enter both a name and a number.")
            return
        }
        viewModelScope.launch {
            book.save(name, number)
            _uiState.value = _uiState.value.copy(
                nameInput = "", numberInput = "", status = "Saved $name.", contacts = book.all()
            )
        }
    }

    fun delete(name: String) {
        viewModelScope.launch {
            book.delete(name)
            _uiState.value = _uiState.value.copy(contacts = book.all(), status = "Removed $name.")
        }
    }
}
