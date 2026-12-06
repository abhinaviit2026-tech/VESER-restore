package com.hedremo.jarvisremote.call

import android.content.Context
import androidx.datastore.preferences.core.booleanPreferencesKey
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch

private val Context.dataStore by preferencesDataStore(name = "call_prefs")

enum class AutoAnswerMode {
    OFF,
    CONTACTS_ONLY,
    FAVORITES_ONLY,
    ALL_CALLS
}

class AutoAnswerPolicy(private val context: Context) {
    private val scope = CoroutineScope(Dispatchers.IO)

    private val _autoAnswerMode = MutableStateFlow(AutoAnswerMode.OFF)
    val autoAnswerMode: StateFlow<AutoAnswerMode> = _autoAnswerMode.asStateFlow()

    private val perContactOverrides = mutableMapOf<String, Boolean>()
    
    var greetingTemplate: String = "Hello, Vesper bol raha hoon. {owner} abhi available nahi hai, aap kya kehna chahte hain?"
    var ownerName: String = "Sir"

    init {
        scope.launch {
            context.dataStore.data.map { prefs ->
                val modeStr = prefs[stringPreferencesKey("auto_answer_mode")] ?: AutoAnswerMode.OFF.name
                AutoAnswerMode.valueOf(modeStr)
            }.collect { mode ->
                _autoAnswerMode.value = mode
            }
        }
    }

    fun setPerContactOverride(number: String, autoAnswer: Boolean) {
        perContactOverrides[number] = autoAnswer
    }

    fun shouldAutoAnswer(callerNumber: String?, callerName: String?): Boolean {
        if (callerNumber != null && perContactOverrides.containsKey(callerNumber)) {
            return perContactOverrides[callerNumber] == true
        }
        
        return when (_autoAnswerMode.value) {
            AutoAnswerMode.OFF -> false
            AutoAnswerMode.ALL_CALLS -> true
            AutoAnswerMode.CONTACTS_ONLY -> callerName != null 
            AutoAnswerMode.FAVORITES_ONLY -> false // To be implemented with contact provider
        }
    }

    fun resolveGreeting(callerName: String?): String {
        val caller = callerName ?: "Aap"
        return greetingTemplate
            .replace("{caller}", caller)
            .replace("{owner}", ownerName)
    }
}
