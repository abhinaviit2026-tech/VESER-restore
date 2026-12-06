package com.hedremo.jarvisremote.call

import android.telecom.Call
import android.telecom.InCallService
import android.telecom.VideoProfile
import android.util.Log
import java.util.concurrent.CopyOnWriteArrayList

class VesperInCallService : InCallService() {
    companion object {
        private const val TAG = "VesperInCallService"
        var instance: VesperInCallService? = null
            private set
    }

    private val calls = CopyOnWriteArrayList<Call>()
    
    override fun onCreate() {
        super.onCreate()
        instance = this
        VesperCallController.init(applicationContext)
    }

    override fun onDestroy() {
        super.onDestroy()
        instance = null
    }

    private val callCallback = object : Call.Callback() {
        override fun onStateChanged(call: Call, state: Int) {
            super.onStateChanged(call, state)
            Log.d(TAG, "Call state changed: $state")
            
            when (state) {
                Call.STATE_DIALING -> VesperCallController.stateMachine.transition(CallState.DIALING)
                Call.STATE_RINGING -> VesperCallController.stateMachine.transition(CallState.RINGING)
                Call.STATE_ACTIVE -> {
                    // onCallConnected() handles CONNECTED + AI_STARTING transitions internally
                    VesperCallController.onCallConnected()
                }
                Call.STATE_DISCONNECTED -> {
                    // onCallEnded() handles ENDED transition and cleanup internally
                    VesperCallController.onCallEnded()
                }
                Call.STATE_HOLDING -> VesperCallController.stateMachine.transition(CallState.HOLD)
            }
        }
    }

    override fun onCallAdded(call: Call) {
        super.onCallAdded(call)
        calls.add(call)
        call.registerCallback(callCallback)
        Log.i(TAG, "Call added: ${call.details}")
        
        VesperCallController.currentCall = call

        @Suppress("DEPRECATION")
        val isRinging = call.state == Call.STATE_RINGING
        val number = call.details.handle?.schemeSpecificPart ?: ""
        val callerName = call.details.callerDisplayName

        if (VesperCallController.stateMachine.currentCallInfo == null) {
            val dir = if (isRinging) CallDirection.INCOMING else CallDirection.OUTGOING
            val defaultMsg = if (dir == CallDirection.OUTGOING) "Hello, main Abhinav hoon. Main aa raha hoon." else null
            VesperCallController.stateMachine.setCallInfo(
                CallInfo(
                    contactName = callerName,
                    phoneNumber = number,
                    direction = dir,
                    openingMessage = defaultMsg,
                    startTime = System.currentTimeMillis()
                )
            )
        }

        if (isRinging) {
            if (VesperCallController.autoAnswerPolicy.shouldAutoAnswer(number, callerName)) {
                call.answer(VideoProfile.STATE_AUDIO_ONLY)
            }
        }
    }

    override fun onCallRemoved(call: Call) {
        super.onCallRemoved(call)
        call.unregisterCallback(callCallback)
        calls.remove(call)
        Log.i(TAG, "Call removed")
        
        if (VesperCallController.currentCall == call) {
            VesperCallController.currentCall = null
            VesperCallController.onCallEnded()
        }
    }
}
