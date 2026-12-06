package com.hedremo.jarvisremote.context

import android.content.Context
import android.media.AudioDeviceInfo
import android.media.AudioManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.Build

data class PocketNetworkStatus(
    val hasActiveNetwork: Boolean,
    val hasInternetCapability: Boolean,
    val isValidated: Boolean,
    val isMetered: Boolean,
    val transport: String?,
)

data class ConnectedAudioAccessory(
    val name: String,
    val connectionType: String,
    val isBluetooth: Boolean,
)

data class PocketDeviceStatus(
    val phoneBattery: PhoneBatteryStatus?,
    val network: PocketNetworkStatus,
    val audioAccessories: List<ConnectedAudioAccessory>,
    val bluetoothAudioBatteries: List<EarbudBatteryStatus>,
    val bluetoothBatteryMessage: String?,
)

/** Produces one concise status answer suitable for a hands-free "check my device" command. */
class PocketDeviceStatusReader(
    context: Context,
    private val batteryReader: DeviceBatteryReader = DeviceBatteryReader(context),
) {

    private val appContext = context.applicationContext

    suspend fun readDeviceStatus(): PocketResult<PocketDeviceStatus> {
        val batteryResult = batteryReader.readPhoneBattery()
        val network = readNetworkStatus()
        val accessories = readAudioAccessories()
        val bluetoothAudioConnected = accessories.any { it.isBluetooth }
        val earbudResult = if (bluetoothAudioConnected) {
            batteryReader.readConnectedEarbudBatteries()
        } else {
            PocketResult.Unavailable("No Bluetooth earbuds are connected.")
        }

        val phoneBattery = (batteryResult as? PocketResult.Success)?.value
        val earbudBatteries = (earbudResult as? PocketResult.Success)?.value.orEmpty()
        val status = PocketDeviceStatus(
            phoneBattery = phoneBattery,
            network = network,
            audioAccessories = accessories,
            bluetoothAudioBatteries = earbudBatteries,
            bluetoothBatteryMessage = if (bluetoothAudioConnected) earbudResult.message else null,
        )
        val message = buildList {
            add(batteryResult.message)
            add(network.toSpokenText())
            add(accessories.toSpokenText())
            if (bluetoothAudioConnected) add(earbudResult.message)
        }.joinToString(" ")
        return PocketResult.Success(status, message)
    }

    fun startBluetoothBatteryMonitoring(): PocketResult<Unit> =
        batteryReader.startBluetoothBatteryMonitoring()

    fun close() = batteryReader.stopBluetoothBatteryMonitoring()

    fun readNetworkStatus(): PocketNetworkStatus {
        val connectivity = appContext.getSystemService(Context.CONNECTIVITY_SERVICE)
            as? ConnectivityManager
            ?: return PocketNetworkStatus(
                hasActiveNetwork = false,
                hasInternetCapability = false,
                isValidated = false,
                isMetered = false,
                transport = null,
            )
        val network = connectivity.activeNetwork
            ?: return PocketNetworkStatus(
                hasActiveNetwork = false,
                hasInternetCapability = false,
                isValidated = false,
                isMetered = false,
                transport = null,
            )
        val capabilities = connectivity.getNetworkCapabilities(network)
            ?: return PocketNetworkStatus(
                hasActiveNetwork = true,
                hasInternetCapability = false,
                isValidated = false,
                isMetered = connectivity.isActiveNetworkMetered,
                transport = null,
            )
        return PocketNetworkStatus(
            hasActiveNetwork = true,
            hasInternetCapability = capabilities.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET),
            isValidated = capabilities.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED),
            isMetered = connectivity.isActiveNetworkMetered,
            transport = capabilities.transportName(),
        )
    }

    fun readAudioAccessories(): List<ConnectedAudioAccessory> {
        val audioManager = appContext.getSystemService(Context.AUDIO_SERVICE) as? AudioManager
            ?: return emptyList()
        return audioManager.getDevices(AudioManager.GET_DEVICES_OUTPUTS)
            .mapNotNull { device ->
                val type = device.accessoryType() ?: return@mapNotNull null
                val name = device.productName?.toString()?.trim().orEmpty()
                    .takeIf { it.isNotEmpty() }
                    ?: type.first
                ConnectedAudioAccessory(
                    name = name,
                    connectionType = type.first,
                    isBluetooth = type.second,
                )
            }
            .distinctBy { it.name.lowercase() }
    }

    private fun PocketNetworkStatus.toSpokenText(): String = when {
        !hasActiveNetwork -> "The phone has no active network connection."
        isValidated -> buildString {
            append("Internet is connected")
            transport?.let { append(" over $it") }
            if (isMetered) append(" on a metered connection")
            append('.')
        }
        hasInternetCapability -> buildString {
            append(transport ?: "The network")
            append(" is connected, but Android hasn't verified internet access.")
        }
        else -> "A network is connected, but it doesn't currently provide internet access."
    }

    private fun List<ConnectedAudioAccessory>.toSpokenText(): String {
        if (isEmpty()) return "No headset or earbuds are connected."
        val labels = joinToString { accessory ->
            if (accessory.name.equals(accessory.connectionType, ignoreCase = true)) {
                accessory.name
            } else {
                "${accessory.name} over ${accessory.connectionType}"
            }
        }
        return "$labels connected."
    }

    private fun NetworkCapabilities.transportName(): String? = when {
        hasTransport(NetworkCapabilities.TRANSPORT_WIFI) -> "Wi-Fi"
        hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) -> "mobile data"
        hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) -> "Ethernet"
        hasTransport(NetworkCapabilities.TRANSPORT_VPN) -> "VPN"
        hasTransport(NetworkCapabilities.TRANSPORT_BLUETOOTH) -> "Bluetooth"
        else -> null
    }

    private fun AudioDeviceInfo.accessoryType(): Pair<String, Boolean>? = when (type) {
        AudioDeviceInfo.TYPE_BLUETOOTH_A2DP -> "Bluetooth audio" to true
        AudioDeviceInfo.TYPE_BLUETOOTH_SCO -> "Bluetooth headset" to true
        AudioDeviceInfo.TYPE_WIRED_HEADSET -> "wired headset" to false
        AudioDeviceInfo.TYPE_WIRED_HEADPHONES -> "wired headphones" to false
        AudioDeviceInfo.TYPE_USB_HEADSET -> "USB headset" to false
        AudioDeviceInfo.TYPE_HEARING_AID -> "hearing aid" to true
        else -> when {
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.S &&
                type == AudioDeviceInfo.TYPE_BLE_HEADSET -> "Bluetooth LE headset" to true
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.S &&
                type == AudioDeviceInfo.TYPE_BLE_SPEAKER -> "Bluetooth LE audio" to true
            else -> null
        }
    }
}
