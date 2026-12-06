package com.hedremo.jarvisremote.call

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.concurrent.locks.ReentrantLock
import kotlin.concurrent.withLock
import android.util.Log

enum class CallState {
    IDLE,
    OUTGOING_REQUESTED,
    DIALING,
    RINGING,
    CONNECTING,
    CONNECTED,
    AI_STARTING,
    AI_ACTIVE,
    AI_SPEAKING,
    CALLER_SPEAKING,
    INTERRUPTED,
    HOLD,
    RECONNECTING,
    DISCONNECTING,
    ENDED,
    FAILED
}

enum class CallDirection { INCOMING, OUTGOING }

data class CallInfo(
    val contactName: String?,
    val phoneNumber: String,
    val direction: CallDirection,
    val openingMessage: String? = null,
    val startTime: Long,
    val connectTime: Long? = null,
    val endTime: Long? = null
)

data class TransitionEntry(
    val timestamp: Long,
    val from: CallState,
    val to: CallState,
    val reason: String
)

class CallStateMachine {
    private val TAG = "CallStateMachine"
    private val lock = ReentrantLock()

    private val _state = MutableStateFlow(CallState.IDLE)
    val state: StateFlow<CallState> = _state.asStateFlow()
    val currentState: StateFlow<CallState> get() = state

    private val _transitionLog = mutableListOf<TransitionEntry>()
    val transitionLog: List<TransitionEntry>
        get() = lock.withLock { _transitionLog.toList() }

    var currentCallInfo: CallInfo? = null
        private set

    fun setCallInfo(info: CallInfo?) {
        lock.withLock {
            currentCallInfo = info
        }
    }

    fun transition(newState: CallState, reason: String = ""): Boolean = lock.withLock {
        val currentState = _state.value
        
        if (!isValidTransition(currentState, newState)) {
            Log.w(TAG, "Invalid transition attempted: $currentState -> $newState")
            return false
        }

        val timestamp = System.currentTimeMillis()
        val formattedTime = java.text.SimpleDateFormat("HH:mm:ss.SSS", java.util.Locale.US).format(java.util.Date(timestamp))
        Log.i(TAG, "[$formattedTime] $currentState → $newState. Reason: $reason")

        _transitionLog.add(TransitionEntry(timestamp, currentState, newState, reason))
        _state.value = newState

        return true
    }

    fun reset() = lock.withLock {
        _state.value = CallState.IDLE
        _transitionLog.clear()
        currentCallInfo = null
    }

    private fun isValidTransition(from: CallState, to: CallState): Boolean {
        if (from == to) return true
        if (to == CallState.ENDED || to == CallState.FAILED || to == CallState.DISCONNECTING || to == CallState.IDLE) return true
        
        return when (from) {
            CallState.IDLE -> to in listOf(CallState.OUTGOING_REQUESTED, CallState.RINGING, CallState.DIALING, CallState.CONNECTING, CallState.CONNECTED)
            CallState.OUTGOING_REQUESTED -> to == CallState.DIALING
            CallState.DIALING -> to in listOf(CallState.RINGING, CallState.CONNECTING, CallState.CONNECTED)
            CallState.RINGING -> to in listOf(CallState.CONNECTING, CallState.CONNECTED)
            CallState.CONNECTING -> to == CallState.CONNECTED
            CallState.CONNECTED -> to in listOf(CallState.AI_STARTING, CallState.HOLD)
            CallState.AI_STARTING -> to in listOf(CallState.AI_ACTIVE, CallState.HOLD)
            CallState.AI_ACTIVE -> to in listOf(CallState.AI_SPEAKING, CallState.CALLER_SPEAKING, CallState.HOLD)
            CallState.AI_SPEAKING -> to in listOf(CallState.AI_ACTIVE, CallState.CALLER_SPEAKING, CallState.INTERRUPTED, CallState.HOLD)
            CallState.CALLER_SPEAKING -> to in listOf(CallState.AI_ACTIVE, CallState.AI_SPEAKING, CallState.HOLD)
            CallState.INTERRUPTED -> to in listOf(CallState.AI_ACTIVE, CallState.CALLER_SPEAKING, CallState.HOLD)
            CallState.HOLD -> to in listOf(CallState.RECONNECTING, CallState.CONNECTED, CallState.AI_ACTIVE)
            CallState.RECONNECTING -> to in listOf(CallState.CONNECTED, CallState.AI_ACTIVE)
            CallState.DISCONNECTING -> to in listOf(CallState.ENDED, CallState.FAILED)
            CallState.ENDED, CallState.FAILED -> false
        }
    }
}
