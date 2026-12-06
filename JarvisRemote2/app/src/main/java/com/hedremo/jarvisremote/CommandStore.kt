package com.hedremo.jarvisremote

import com.hedremo.jarvisremote.model.Command

/**
 * In-memory command history shared across screens.
 * In production this would be a ViewModel + Room DB.
 */
object CommandStore {
    val history = mutableListOf<Command>()

    fun add(cmd: Command) {
        history.add(0, cmd)           // newest first
        if (history.size > 200) history.removeAt(history.lastIndex)
    }
}
