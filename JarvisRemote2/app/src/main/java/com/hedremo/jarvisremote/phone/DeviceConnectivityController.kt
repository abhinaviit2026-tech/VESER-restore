package com.hedremo.jarvisremote.phone

import android.content.Context
import android.content.Intent
import android.os.Build
import android.provider.Settings
import com.hedremo.jarvisremote.service.ScreenReaderService

/** Uses Android's public Settings surfaces for user-requested connectivity changes. */
class DeviceConnectivityController(private val context: Context) {
    enum class Target(val spokenName: String) {
        WIFI("Wi-Fi"), BLUETOOTH("Bluetooth"), HOTSPOT("hotspot"),
        MOBILE_DATA("mobile data"), INTERNET("internet")
    }

    fun set(targetName: String, enabled: Boolean, onResult: (Boolean, String) -> Unit): String {
        val target = parseTarget(targetName)
            ?: return "I can control Wi-Fi, Bluetooth, hotspot, mobile data, or internet."
        val intent = settingsIntent(target).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        if (!ScreenReaderService.isRunning()) {
            return try {
                context.startActivity(intent)
                "I opened ${target.spokenName} settings. Enable Vesper Screen Control in Accessibility for hands-free toggling."
            } catch (e: Exception) {
                "I couldn't open ${target.spokenName} settings: ${e.message}"
            }
        }
        ScreenReaderService.requestConnectivityToggle(context, target, enabled, intent, onResult)
        return "Turning ${target.spokenName} ${if (enabled) "on" else "off"}."
    }

    private fun parseTarget(raw: String): Target? {
        val value = raw.trim().lowercase().replace('_', ' ')
        return when {
            "hotspot" in value || "tether" in value -> Target.HOTSPOT
            "bluetooth" in value || "blutooth" in value -> Target.BLUETOOTH
            "mobile" in value || "cellular" in value || "data" in value -> Target.MOBILE_DATA
            "wifi" in value || "wi-fi" in value || "wireless" in value -> Target.WIFI
            "internet" in value -> Target.INTERNET
            else -> null
        }
    }

    private fun settingsIntent(target: Target): Intent = when (target) {
        Target.WIFI -> if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q)
            Intent(Settings.Panel.ACTION_WIFI) else Intent(Settings.ACTION_WIFI_SETTINGS)
        Target.INTERNET -> if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q)
            Intent(Settings.Panel.ACTION_INTERNET_CONNECTIVITY) else Intent(Settings.ACTION_WIRELESS_SETTINGS)
        Target.BLUETOOTH -> Intent(Settings.ACTION_BLUETOOTH_SETTINGS)
        Target.HOTSPOT -> Intent("android.settings.TETHER_SETTINGS")
        Target.MOBILE_DATA -> Intent(Settings.ACTION_DATA_ROAMING_SETTINGS)
    }
}
