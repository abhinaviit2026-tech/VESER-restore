package com.hedremo.jarvisremote

import android.content.Intent
import android.os.Bundle
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.google.android.material.switchmaterial.SwitchMaterial
import com.hedremo.jarvisremote.databinding.ActivityConnectionBinding
import com.hedremo.jarvisremote.model.ConnectionConfig
import com.hedremo.jarvisremote.model.PreferencesManager
import com.hedremo.jarvisremote.network.NetworkManager
import com.hedremo.jarvisremote.service.JarvisListenerService
import kotlinx.coroutines.launch

/**
 * ConnectionActivity — Settings screen.
 *
 * Lets the user:
 *  • Switch between WiFi (local IP) and Remote (ngrok URL)
 *  • Save addresses persistently via DataStore
 *  • Toggle the background listener service (wake word in background)
 *  • Test the connection with a ping
 *  • View command history
 */
class ConnectionActivity : AppCompatActivity() {

    private lateinit var binding: ActivityConnectionBinding
    private lateinit var prefs: PreferencesManager

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityConnectionBinding.inflate(layoutInflater)
        setContentView(binding.root)

        prefs = PreferencesManager(this)

        binding.btnBack.setOnClickListener { finish() }

        // Load saved settings
        lifecycleScope.launch {
            prefs.configFlow.collect { config ->
                runOnUiThread {
                    binding.etWifiAddress.setText(config.address)
                    binding.etRemoteUrl.setText(config.remoteUrl)
                    if (config.mode == ConnectionConfig.Mode.REMOTE) {
                        binding.toggleMode.check(R.id.btnModeRemote)
                    } else {
                        binding.toggleMode.check(R.id.btnModeWifi)
                    }
                    binding.switchAutoConnect.isChecked = config.autoConnect
                    if (config.authToken.isNotBlank()) NetworkManager.authToken = config.authToken
                }
            }
        }

        // Mode toggle
        binding.toggleMode.addOnButtonCheckedListener { _, checkedId, isChecked ->
            if (!isChecked) return@addOnButtonCheckedListener
            NetworkManager.mode = if (checkedId == R.id.btnModeRemote)
                NetworkManager.Mode.REMOTE else NetworkManager.Mode.WIFI
        }

        // Save button
        binding.btnSave.setOnClickListener {
            val wifiAddr  = binding.etWifiAddress.text?.toString()?.trim() ?: ""
            val remoteUrl = binding.etRemoteUrl.text?.toString()?.trim() ?: ""
            val mode = if (binding.toggleMode.checkedButtonId == R.id.btnModeRemote)
                ConnectionConfig.Mode.REMOTE else ConnectionConfig.Mode.WIFI

            val config = ConnectionConfig(
                address     = wifiAddr,
                mode        = mode,
                remoteUrl   = remoteUrl,
                autoConnect = binding.switchAutoConnect.isChecked,
                authToken   = NetworkManager.authToken
            )

            lifecycleScope.launch {
                prefs.save(config)
                NetworkManager.serverAddress = config.resolvedUrl
                    .removePrefix("http://").removePrefix("https://")
                NetworkManager.mode = if (mode == ConnectionConfig.Mode.REMOTE)
                    NetworkManager.Mode.REMOTE else NetworkManager.Mode.WIFI
                runOnUiThread {
                    Toast.makeText(this@ConnectionActivity, "Settings saved.", Toast.LENGTH_SHORT).show()
                }
            }
        }

        binding.btnPair.setOnClickListener {
            val code = binding.etPairCode.text?.toString()?.trim() ?: ""
            if (code.length != 6) { binding.tvPingResult.text = "Enter the 6-digit code shown by Vesper."; return@setOnClickListener }
            lifecycleScope.launch {
                val result = NetworkManager.pair(code, android.os.Build.MODEL)
                result.onSuccess { token -> prefs.saveAuthToken(token) }
                runOnUiThread {
                    binding.tvPingResult.text = if (result.isSuccess) "Phone paired securely." else "Pairing failed: ${result.exceptionOrNull()?.message}"
                }
            }
        }

        // Ping test
        binding.btnPing.setOnClickListener {
            binding.tvPingResult.text = "Pinging…"
            lifecycleScope.launch {
                val ok = NetworkManager.ping()
                runOnUiThread {
                    binding.tvPingResult.text = if (ok) "✅  Server is online!" else "❌  Cannot reach server."
                    binding.tvPingResult.setTextColor(
                        getColor(if (ok) R.color.jarvis_green else R.color.jarvis_red)
                    )
                }
            }
        }

        // Background listener toggle
        binding.switchListener.setOnCheckedChangeListener { _, checked ->
            val svcIntent = Intent(this, JarvisListenerService::class.java)
            if (checked) {
                startForegroundService(svcIntent)
                Toast.makeText(this, "Background listener started.", Toast.LENGTH_SHORT).show()
            } else {
                stopService(svcIntent)
                Toast.makeText(this, "Background listener stopped.", Toast.LENGTH_SHORT).show()
            }
        }

        // History button
        binding.btnHistory.setOnClickListener {
            startActivity(Intent(this, HistoryActivity::class.java))
        }
    }
}
