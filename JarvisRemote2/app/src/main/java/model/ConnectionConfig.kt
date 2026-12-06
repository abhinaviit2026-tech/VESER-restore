package com.hedremo.jarvisremote.model

/**
 * Saved connection configuration.
 * Persisted via DataStore so the user doesn't re-type IP every launch.
 */
data class ConnectionConfig(
    val address: String = "192.168.1.100:5000",
    val mode: Mode = Mode.WIFI,
    val autoConnect: Boolean = true,
    val remoteUrl: String = "",         // ngrok / Tailscale URL
    val authToken: String = ""
) {
    enum class Mode { WIFI, REMOTE }

    /** The URL actually used for HTTP/WebSocket connections. */
    val resolvedUrl: String
        get() = when (mode) {
            Mode.WIFI   -> if (address.startsWith("http")) address else "http://$address"
            Mode.REMOTE -> {
                val host = remoteUrl.ifBlank { address }
                when {
                    host.startsWith("http://") || host.startsWith("https://") -> host
                    host.startsWith("100.") -> "http://$host"
                    else -> "https://$host"
                }
            }
        }

    /** Human-readable label */
    val label: String
        get() = when (mode) {
            Mode.WIFI   -> "WiFi · $address"
            Mode.REMOTE -> "Remote · ${remoteUrl.take(30)}"
        }
}
