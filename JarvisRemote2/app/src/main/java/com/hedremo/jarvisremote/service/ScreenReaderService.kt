package com.hedremo.jarvisremote.service

import android.accessibilityservice.AccessibilityService
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import com.hedremo.jarvisremote.phone.DeviceConnectivityController

/** Reads the foreground screen and operates Settings only after an explicit user command. */
class ScreenReaderService : AccessibilityService() {
    companion object {
        private const val TAG = "VesperScreen"
        @Volatile private var instance: ScreenReaderService? = null

        fun isRunning(): Boolean = instance != null
        fun readCurrentScreen(): String? {
            val svc = instance ?: return null
            val root = svc.rootInActiveWindow ?: return "The screen appears to be empty or unreadable."
            val sb = StringBuilder()
            svc.collectText(root, sb)
            return sb.toString().trim().ifBlank { "Nothing readable on the screen right now." }
        }
        fun currentApp(): String? = instance?.rootInActiveWindow?.packageName?.toString()

        fun requestConnectivityToggle(
            context: Context,
            target: DeviceConnectivityController.Target,
            enabled: Boolean,
            settingsIntent: Intent,
            onResult: (Boolean, String) -> Unit
        ) {
            val svc = instance
            if (svc == null) {
                onResult(false, "Vesper Screen Control is not enabled in Accessibility settings.")
                return
            }
            svc.pendingToggle = PendingToggle(target, enabled, onResult)
            svc.deadlineMs = System.currentTimeMillis() + 12_000L
            try {
                context.startActivity(settingsIntent)
                svc.handler.postDelayed(svc::pollConnectivityToggle, 700L)
            } catch (e: Exception) {
                svc.finishToggle(false, "Couldn't open ${target.spokenName} settings: ${e.message}")
            }
        }
    }

    private data class PendingToggle(
        val target: DeviceConnectivityController.Target,
        val enabled: Boolean,
        val callback: (Boolean, String) -> Unit
    )
    private val handler = Handler(Looper.getMainLooper())
    private var pendingToggle: PendingToggle? = null
    private var deadlineMs = 0L

    override fun onServiceConnected() {
        super.onServiceConnected(); instance = this; Log.i(TAG, "Screen control connected")
    }
    override fun onDestroy() {
        handler.removeCallbacksAndMessages(null)
        if (instance === this) instance = null
        super.onDestroy()
    }
    override fun onInterrupt() {}
    override fun onAccessibilityEvent(event: AccessibilityEvent?) {}

    private fun collectText(node: AccessibilityNodeInfo?, sb: StringBuilder, depth: Int = 0) {
        if (node == null || depth > 60) return
        val text = node.text?.toString()?.trim()
        val description = node.contentDescription?.toString()?.trim()
        if (!text.isNullOrBlank()) sb.append(text).append('\n')
        else if (!description.isNullOrBlank()) sb.append(description).append('\n')
        for (i in 0 until node.childCount) collectText(node.getChild(i), sb, depth + 1)
    }

    private fun pollConnectivityToggle() {
        val pending = pendingToggle ?: return
        if (System.currentTimeMillis() > deadlineMs) {
            finishToggle(false, "I opened ${pending.target.spokenName} settings, but couldn't find its switch on this phone. Please tap it once manually.")
            return
        }
        val root = rootInActiveWindow
        if (root == null) { retry(); return }

        if (pending.target == DeviceConnectivityController.Target.HOTSPOT &&
            findSwitchNearLabels(root, hotspotSwitchLabels()) == null) {
            val row = findByLabels(root, listOf("Wi-Fi hotspot", "Wifi hotspot", "Mobile hotspot", "हॉटस्पॉट"))
            if (row != null && clickNodeOrParent(row)) {
                handler.postDelayed(::pollConnectivityToggle, 600L); return
            }
        }

        val labels = when (pending.target) {
            DeviceConnectivityController.Target.WIFI -> listOf("Use Wi-Fi", "Wi-Fi", "Wifi", "वाई-फ़ाई")
            DeviceConnectivityController.Target.BLUETOOTH -> listOf("Use Bluetooth", "Bluetooth", "ब्लूटूथ")
            DeviceConnectivityController.Target.HOTSPOT -> hotspotSwitchLabels()
            DeviceConnectivityController.Target.MOBILE_DATA -> listOf("Mobile data", "Use mobile data", "Cellular data", "मोबाइल डेटा")
            DeviceConnectivityController.Target.INTERNET -> listOf("Mobile data", "Wi-Fi", "Internet", "इंटरनेट")
        }
        val toggle = findSwitchNearLabels(root, labels) ?: findFirstSwitch(root)
        if (toggle == null) { retry(); return }
        val state = if (pending.enabled) "on" else "off"
        if (toggle.isCheckable && toggle.isChecked == pending.enabled) {
            finishToggle(true, "${pending.target.spokenName} is already $state.")
        } else if (clickNodeOrParent(toggle)) {
            finishToggle(true, "${pending.target.spokenName} turned $state.")
        } else retry()
    }

    private fun retry() = handler.postDelayed(::pollConnectivityToggle, 350L)
    private fun hotspotSwitchLabels() = listOf(
        "Use Wi-Fi hotspot", "Wi-Fi hotspot", "Mobile hotspot", "Portable hotspot", "हॉटस्पॉट"
    )
    private fun findByLabels(node: AccessibilityNodeInfo?, labels: List<String>): AccessibilityNodeInfo? {
        if (node == null) return null
        val value = (node.text ?: node.contentDescription)?.toString()?.trim().orEmpty()
        if (labels.any { value.equals(it, ignoreCase = true) }) return node
        for (i in 0 until node.childCount) findByLabels(node.getChild(i), labels)?.let { return it }
        return null
    }
    private fun findSwitchNearLabels(root: AccessibilityNodeInfo, labels: List<String>): AccessibilityNodeInfo? {
        val label = findByLabels(root, labels) ?: return null
        if (label.isCheckable || label.className?.toString()?.contains("Switch") == true) return label
        var container: AccessibilityNodeInfo? = label.parent
        repeat(4) { findFirstSwitch(container)?.let { return it }; container = container?.parent }
        return null
    }
    private fun findFirstSwitch(node: AccessibilityNodeInfo?): AccessibilityNodeInfo? {
        if (node == null) return null
        val cls = node.className?.toString().orEmpty()
        if (node.isCheckable || cls.contains("Switch") || cls.contains("ToggleButton")) return node
        for (i in 0 until node.childCount) findFirstSwitch(node.getChild(i))?.let { return it }
        return null
    }
    private fun clickNodeOrParent(node: AccessibilityNodeInfo): Boolean {
        var current: AccessibilityNodeInfo? = node
        repeat(5) {
            val candidate = current
            if (candidate?.isClickable == true && candidate.performAction(AccessibilityNodeInfo.ACTION_CLICK)) return true
            current = candidate?.parent
        }
        return false
    }
    private fun finishToggle(success: Boolean, message: String) {
        val callback = pendingToggle?.callback ?: return
        pendingToggle = null
        handler.removeCallbacks(::pollConnectivityToggle)
        callback(success, message)
    }
}
