package com.hedremo.jarvisremote.context

import android.Manifest
import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.os.BatteryManager
import android.os.Build
import androidx.core.content.ContextCompat
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeoutOrNull
import java.util.concurrent.ConcurrentHashMap
import kotlin.coroutines.resume
import kotlin.math.roundToInt

data class PhoneBatteryStatus(
    val levelPercent: Int,
    val isCharging: Boolean,
    val powerSource: String?,
    val health: String,
    val temperatureCelsius: Double?,
)

data class EarbudBatteryStatus(
    val deviceName: String,
    val levelPercent: Int?,
    val observedAtMillis: Long?,
)

/**
 * Reads the phone battery and monitors the battery broadcast emitted by many Bluetooth headsets.
 * Android has no universal public API for polling an arbitrary earbud's battery, so a connected
 * device can legitimately be returned with a null percentage until its firmware reports a value.
 */
class DeviceBatteryReader(context: Context) {

    private data class ObservedBattery(val levelPercent: Int, val observedAtMillis: Long)

    private val appContext = context.applicationContext
    private val observedBluetoothBatteries = ConcurrentHashMap<String, ObservedBattery>()

    @Volatile
    private var receiverRegistered = false

    private val batteryReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            if (intent?.action != ACTION_BLUETOOTH_BATTERY_CHANGED) return
            val level = intent.getIntExtra(EXTRA_BLUETOOTH_BATTERY_LEVEL, BATTERY_LEVEL_UNKNOWN)
            if (level !in 0..100) return
            val device = intent.bluetoothDeviceExtra() ?: return
            val key = runCatching { device.address }.getOrNull() ?: return
            observedBluetoothBatteries[key] = ObservedBattery(level, System.currentTimeMillis())
        }
    }

    fun readPhoneBattery(): PocketResult<PhoneBatteryStatus> {
        val intent = runCatching {
            appContext.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        }.getOrNull() ?: return PocketResult.Unavailable(
            "I couldn't read the phone battery status right now."
        )

        val level = intent.getIntExtra(BatteryManager.EXTRA_LEVEL, -1)
        val scale = intent.getIntExtra(BatteryManager.EXTRA_SCALE, -1)
        if (level < 0 || scale <= 0) {
            return PocketResult.Unavailable("Android didn't provide a valid phone battery level.")
        }

        val percent = ((level.toDouble() / scale) * 100.0).roundToInt().coerceIn(0, 100)
        val status = intent.getIntExtra(BatteryManager.EXTRA_STATUS, BatteryManager.BATTERY_STATUS_UNKNOWN)
        val plugged = intent.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0)
        val temperatureTenths = intent.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, Int.MIN_VALUE)
        val value = PhoneBatteryStatus(
            levelPercent = percent,
            isCharging = status == BatteryManager.BATTERY_STATUS_CHARGING ||
                status == BatteryManager.BATTERY_STATUS_FULL,
            powerSource = powerSourceName(plugged),
            health = batteryHealthName(
                intent.getIntExtra(BatteryManager.EXTRA_HEALTH, BatteryManager.BATTERY_HEALTH_UNKNOWN)
            ),
            temperatureCelsius = temperatureTenths
                .takeUnless { it == Int.MIN_VALUE }
                ?.div(10.0),
        )

        val chargingText = when {
            value.isCharging && value.powerSource != null -> " and charging via ${value.powerSource}"
            value.isCharging -> " and charging"
            else -> " and not charging"
        }
        return PocketResult.Success(
            value,
            "Phone battery is ${value.levelPercent} percent$chargingText.",
        )
    }

    /**
     * Starts listening for headset battery reports. Keep this reader for the service lifetime and
     * call [stopBluetoothBatteryMonitoring] when the owning service is destroyed.
     */
    @Synchronized
    fun startBluetoothBatteryMonitoring(): PocketResult<Unit> {
        bluetoothPermissionResult()?.let { return it }
        if (receiverRegistered) {
            return PocketResult.Success(Unit, "Bluetooth accessory battery monitoring is active.")
        }

        return try {
            ContextCompat.registerReceiver(
                appContext,
                batteryReceiver,
                IntentFilter(ACTION_BLUETOOTH_BATTERY_CHANGED),
                ContextCompat.RECEIVER_EXPORTED,
            )
            receiverRegistered = true
            PocketResult.Success(Unit, "Bluetooth accessory battery monitoring is active.")
        } catch (_: SecurityException) {
            PocketResult.PermissionRequired(
                Manifest.permission.BLUETOOTH_CONNECT,
                "I need Nearby devices permission to read the connected earbud battery.",
            )
        } catch (_: Exception) {
            PocketResult.Unavailable(
                "This phone doesn't expose Bluetooth accessory battery reports to apps."
            )
        }
    }

    @Synchronized
    fun stopBluetoothBatteryMonitoring() {
        if (!receiverRegistered) return
        runCatching { appContext.unregisterReceiver(batteryReceiver) }
        receiverRegistered = false
    }

    /** Returns all currently connected Bluetooth audio devices, with best-effort battery levels. */
    @SuppressLint("MissingPermission")
    suspend fun readConnectedEarbudBatteries(): PocketResult<List<EarbudBatteryStatus>> {
        bluetoothPermissionResult()?.let { return it }
        startBluetoothBatteryMonitoring()

        val manager = appContext.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager
            ?: return PocketResult.Unavailable("Bluetooth isn't available on this phone.")
        val adapter = manager.adapter
            ?: return PocketResult.Unavailable("Bluetooth isn't available on this phone.")
        if (!adapter.isEnabled) {
            return PocketResult.Unavailable("Bluetooth is off, so I can't read the earbud battery.")
        }

        val profiles = buildList {
            add(BluetoothProfile.A2DP)
            add(BluetoothProfile.HEADSET)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) add(BluetoothProfile.HEARING_AID)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) add(BluetoothProfile.LE_AUDIO)
        }
        val devices = coroutineScope {
            profiles.map { profile -> async { connectedDevices(adapter, profile) } }
                .awaitAll()
                .flatten()
        }.distinctBy { runCatching { it.address }.getOrNull() ?: it.hashCode().toString() }

        if (devices.isEmpty()) {
            return PocketResult.Unavailable("No Bluetooth earbuds or audio device is connected.")
        }

        val statuses = devices.mapIndexed { index, device ->
            val key = runCatching { device.address }.getOrNull()
            val observation = key?.let(observedBluetoothBatteries::get)
            EarbudBatteryStatus(
                deviceName = device.displayNameOrFallback(index + 1),
                levelPercent = observation?.levelPercent,
                observedAtMillis = observation?.observedAtMillis,
            )
        }
        val known = statuses.filter { it.levelPercent != null }
        val message = if (known.isNotEmpty()) {
            known.joinToString(prefix = "", separator = ", ", postfix = ".") {
                "${it.deviceName} last reported battery at ${it.levelPercent} percent"
            }
        } else {
            val names = statuses.joinToString { it.deviceName }
            val verb = if (statuses.size == 1) "is" else "are"
            "$names $verb connected, but Android isn't exposing its battery percentage. " +
                "Some earbuds only report battery to the system Bluetooth screen."
        }
        return PocketResult.Success(statuses, message)
    }

    private fun bluetoothPermissionResult(): PocketResult.PermissionRequired? {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) return null
        val granted = ContextCompat.checkSelfPermission(
            appContext,
            Manifest.permission.BLUETOOTH_CONNECT,
        ) == PackageManager.PERMISSION_GRANTED
        return if (granted) null else PocketResult.PermissionRequired(
            Manifest.permission.BLUETOOTH_CONNECT,
            "I need Nearby devices permission to check the connected earbud battery.",
        )
    }

    @SuppressLint("MissingPermission")
    private suspend fun connectedDevices(
        adapter: BluetoothAdapter,
        profile: Int,
    ): List<BluetoothDevice> = withTimeoutOrNull(PROFILE_QUERY_TIMEOUT_MS) {
        suspendCancellableCoroutine { continuation ->
            val listener = object : BluetoothProfile.ServiceListener {
                override fun onServiceConnected(connectedProfile: Int, proxy: BluetoothProfile) {
                    val devices = runCatching { proxy.connectedDevices.toList() }.getOrDefault(emptyList())
                    if (continuation.isActive) continuation.resume(devices)
                    runCatching { adapter.closeProfileProxy(connectedProfile, proxy) }
                }

                override fun onServiceDisconnected(disconnectedProfile: Int) {
                    if (continuation.isActive) continuation.resume(emptyList())
                }
            }

            val requested = runCatching {
                adapter.getProfileProxy(appContext, listener, profile)
            }.getOrDefault(false)
            if (!requested && continuation.isActive) continuation.resume(emptyList())
        }
    } ?: emptyList()

    @SuppressLint("MissingPermission")
    private fun BluetoothDevice.displayNameOrFallback(index: Int): String {
        val label = runCatching {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) alias ?: name else name
        }.getOrNull()?.trim()
        return label?.takeIf { it.isNotEmpty() } ?: "Bluetooth audio device $index"
    }

    private fun Intent.bluetoothDeviceExtra(): BluetoothDevice? =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            getParcelableExtra(BluetoothDevice.EXTRA_DEVICE, BluetoothDevice::class.java)
        } else {
            @Suppress("DEPRECATION")
            getParcelableExtra(BluetoothDevice.EXTRA_DEVICE)
        }

    private fun powerSourceName(plugged: Int): String? = when (plugged) {
        BatteryManager.BATTERY_PLUGGED_AC -> "charger"
        BatteryManager.BATTERY_PLUGGED_USB -> "USB"
        BatteryManager.BATTERY_PLUGGED_WIRELESS -> "wireless charging"
        else -> if (
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            plugged == BatteryManager.BATTERY_PLUGGED_DOCK
        ) "dock" else null
    }

    private fun batteryHealthName(health: Int): String = when (health) {
        BatteryManager.BATTERY_HEALTH_GOOD -> "good"
        BatteryManager.BATTERY_HEALTH_COLD -> "cold"
        BatteryManager.BATTERY_HEALTH_OVERHEAT -> "overheating"
        BatteryManager.BATTERY_HEALTH_DEAD -> "dead"
        BatteryManager.BATTERY_HEALTH_OVER_VOLTAGE -> "over voltage"
        BatteryManager.BATTERY_HEALTH_UNSPECIFIED_FAILURE -> "failure"
        else -> "unknown"
    }

    private companion object {
        // Widely implemented Android Bluetooth-stack broadcast; not every headset reports it.
        const val ACTION_BLUETOOTH_BATTERY_CHANGED =
            "android.bluetooth.device.action.BATTERY_LEVEL_CHANGED"
        const val EXTRA_BLUETOOTH_BATTERY_LEVEL =
            "android.bluetooth.device.extra.BATTERY_LEVEL"
        const val BATTERY_LEVEL_UNKNOWN = -1
        const val PROFILE_QUERY_TIMEOUT_MS = 1_500L
    }
}
