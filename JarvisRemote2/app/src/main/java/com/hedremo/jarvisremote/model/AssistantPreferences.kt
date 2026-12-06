package com.hedremo.jarvisremote.model

import android.content.Context

/** Small synchronous flags needed by services before DataStore collection is available. */
class AssistantPreferences(context: Context) {
    private val prefs = context.applicationContext.getSharedPreferences(
        "vesper_assistant",
        Context.MODE_PRIVATE
    )

    var pocketModeEnabled: Boolean
        get() = prefs.getBoolean(KEY_POCKET_MODE, false)
        set(value) { prefs.edit().putBoolean(KEY_POCKET_MODE, value).apply() }

    companion object {
        private const val KEY_POCKET_MODE = "pocket_mode_enabled"
    }
}
