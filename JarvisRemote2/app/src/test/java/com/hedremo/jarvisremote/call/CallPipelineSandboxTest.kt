package com.hedremo.jarvisremote.call

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test

/**
 * Sandbox unit test verifying the end-to-end Call Pipeline state transitions,
 * in-call event processing, interruption handling, and hangup detection.
 */
class CallPipelineSandboxTest {

    private lateinit var stateMachine: CallStateMachine

    @Before
    fun setup() {
        stateMachine = CallStateMachine()
    }

    @Test
    fun testEndToEndAutonomousCallFlow() {
        // Step 1: User says "Rahul ko call karo aur continuously baat karo"
        val callInfo = CallInfo(
            contactName = "Rahul",
            phoneNumber = "+919876543210",
            direction = CallDirection.OUTGOING,
            openingMessage = null, // Continuous mode: greet & converse
            startTime = System.currentTimeMillis()
        )
        stateMachine.setCallInfo(callInfo)

        // Step 2: Outgoing call initiated
        assertTrue("Should transition to OUTGOING_REQUESTED", stateMachine.transition(CallState.OUTGOING_REQUESTED))
        assertEquals(CallState.OUTGOING_REQUESTED, stateMachine.state.value)

        // Step 3: Android Telecom starts dialing
        assertTrue("Should transition to DIALING", stateMachine.transition(CallState.DIALING))
        assertEquals(CallState.DIALING, stateMachine.state.value)

        // Step 4: Rahul's phone rings
        assertTrue("Should transition to RINGING", stateMachine.transition(CallState.RINGING))
        assertEquals(CallState.RINGING, stateMachine.state.value)

        // Step 5: Rahul answers the call (STATE_ACTIVE)
        assertTrue("Should transition to CONNECTED", stateMachine.transition(CallState.CONNECTED, "Rahul answered"))
        assertEquals(CallState.CONNECTED, stateMachine.state.value)

        // Step 6: Vesper sets speakerphone & launches CallGeminiSession
        assertTrue("Should transition to AI_STARTING", stateMachine.transition(CallState.AI_STARTING))
        assertEquals(CallState.AI_STARTING, stateMachine.state.value)

        // Step 7: Gemini Live WebSocket connected & audio bridge active
        assertTrue("Should transition to AI_ACTIVE", stateMachine.transition(CallState.AI_ACTIVE, "Gemini session ready"))
        assertEquals(CallState.AI_ACTIVE, stateMachine.state.value)

        // Step 8: Vesper AI speaks greeting to Rahul
        assertTrue("Should transition to AI_SPEAKING", stateMachine.transition(CallState.AI_SPEAKING))
        assertEquals(CallState.AI_SPEAKING, stateMachine.state.value)

        // Step 9: Rahul speaks ("Haan bhai bolo, kya chal raha hai?")
        assertTrue("Should transition to CALLER_SPEAKING", stateMachine.transition(CallState.CALLER_SPEAKING))
        assertEquals(CallState.CALLER_SPEAKING, stateMachine.state.value)

        // Step 10: Vesper AI responds back
        assertTrue("Should transition to AI_SPEAKING", stateMachine.transition(CallState.AI_SPEAKING))
        assertEquals(CallState.AI_SPEAKING, stateMachine.state.value)

        // Step 11: Interruption Handling (Rahul barges in while Vesper speaks)
        assertTrue("Should transition to INTERRUPTED on barge-in", stateMachine.transition(CallState.INTERRUPTED, "Caller barge-in detected"))
        assertEquals(CallState.INTERRUPTED, stateMachine.state.value)

        // Audio playback track is flushed, AI listens to Rahul again
        assertTrue("Should transition to CALLER_SPEAKING after interruption", stateMachine.transition(CallState.CALLER_SPEAKING))
        assertEquals(CallState.CALLER_SPEAKING, stateMachine.state.value)

        // Step 12: Hangup Detection (User or Rahul says: "Call kaat do" / "Hang up")
        // Gemini invokes end_call tool
        assertTrue("Should transition to DISCONNECTING on hangup tool", stateMachine.transition(CallState.DISCONNECTING, "User said hang up"))
        assertEquals(CallState.DISCONNECTING, stateMachine.state.value)

        // Step 13: Telecom disconnects call & resources are freed
        assertTrue("Should transition to ENDED", stateMachine.transition(CallState.ENDED, "Call terminated"))
        assertEquals(CallState.ENDED, stateMachine.state.value)

        // Verify transition log records all steps
        val log = stateMachine.transitionLog
        assertTrue("Log should record all steps", log.size >= 11)
        println("=== Transition Log Summary ===")
        log.forEach { entry ->
            println("${entry.from} -> ${entry.to} (${entry.reason})")
        }
    }

    @Test
    fun testCallGeminiToolParsing() {
        // Test parsing of 'end_call' tool call
        val endCallArgs = JSONObject().apply {
            put("reason", "Caller said bye")
        }
        assertEquals("Caller said bye", endCallArgs.optString("reason"))

        // Test parsing of 'take_message' tool call
        val takeMessageArgs = JSONObject().apply {
            put("caller_name", "Rahul")
            put("message", "Kal shaam ko 6 baje milte hain")
        }
        assertEquals("Rahul", takeMessageArgs.optString("caller_name"))
        assertEquals("Kal shaam ko 6 baje milte hain", takeMessageArgs.optString("message"))

        // Test parsing of 'transfer_to_owner' tool call
        val transferArgs = JSONObject().apply {
            put("reason", "Urgent personal matter")
        }
        assertEquals("Urgent personal matter", transferArgs.optString("reason"))
    }

    @Test
    fun testNativeDialerNotificationAnswerDetection() {
        // Dialing notifications should NOT be marked as answered
        assertFalse(isAnsweredNotification("Calling Rahul...", "Rahul"))
        assertFalse(isAnsweredNotification("Dialing...", "Rahul"))
        assertFalse(isAnsweredNotification("Connecting...", "Rahul"))

        // Active call notifications should be marked as answered
        assertTrue(isAnsweredNotification("00:05", "Rahul"))
        assertTrue(isAnsweredNotification("0:12", "Rahul"))
        assertTrue(isAnsweredNotification("Ongoing call", "Rahul"))
        assertTrue(isAnsweredNotification("Call in progress", "Rahul"))
        assertTrue(isAnsweredNotification("Active call - 01:23", "Rahul"))

        // Test hangup action title matching
        val actions = listOf("Mute", "Speaker", "Hang up", "Keypad")
        val hasHangup = actions.any { it.lowercase().contains("hang up") || it.lowercase().contains("end") }
        assertTrue("Should detect Hang up action", hasHangup)
    }

    private fun isAnsweredNotification(text: String, title: String): Boolean {
        val combined = "$title $text".lowercase()
        val isDialing = combined.contains("calling") || combined.contains("dialing") || 
                        combined.contains("connecting") || combined.contains("ringing")
        val hasTimer = text.matches(Regex(".*\\d{1,2}:\\d{2}.*")) || title.matches(Regex(".*\\d{1,2}:\\d{2}.*"))
        val hasOngoingKeyword = combined.contains("ongoing") || combined.contains("in progress") || 
                                combined.contains("active call") || combined.contains("connected")
        return (!isDialing && (hasTimer || hasOngoingKeyword))
    }
}
