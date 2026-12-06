package com.hedremo.jarvisremote

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import androidx.activity.compose.setContent
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import com.hedremo.jarvisremote.model.PreferencesManager
import com.hedremo.jarvisremote.network.NetworkManager
import kotlinx.coroutines.delay
import com.hedremo.jarvisremote.phone.LockGuard
import com.hedremo.jarvisremote.model.AssistantPreferences
import com.hedremo.jarvisremote.service.VesperService
import com.hedremo.jarvisremote.ui.navigation.JarvisNavHost
import com.hedremo.jarvisremote.ui.theme.JarvisRemoteTheme
import kotlinx.coroutines.launch

/**
 * FragmentActivity (required by BiometricPrompt) hosting the Compose UI. Also the surface that
 * shows the biometric prompt when VesperService defers a locked-phone action.
 */
class MainActivity : FragmentActivity() {

    private val PERM_REQUEST = 101

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        requestPermissions()

        setContent {
            JarvisRemoteTheme {
                JarvisNavHost(onOpenSwiggy = { SwiggySheet(this@MainActivity).show() })
            }
        }
        com.hedremo.jarvisremote.call.VesperCallController.init(applicationContext)

        if (
            AssistantPreferences(this).pocketModeEnabled &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) ==
                PackageManager.PERMISSION_GRANTED
        ) {
            ContextCompat.startForegroundService(
                this,
                Intent(this, VesperService::class.java).setAction(VesperService.ACTION_START)
            )
        }
        handleBiometricIntent(intent)
        watchDesktopHandoffs()
    }

    private fun watchDesktopHandoffs() {
        val handoffPrefs = getSharedPreferences("vesper_handoff", MODE_PRIVATE)
        var lastModelEvent = handoffPrefs.getString("last_model_event", null)
        var nextModelAttempt = 0L
        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.RESUMED) {
                launch { PreferencesManager(this@MainActivity).configFlow.collect(NetworkManager::applyConnection) }
                while (true) {
                    if (NetworkManager.authToken.isNotBlank()) {
                        val handoff = NetworkManager.latestModelHandoff()
                        if (handoff != null && handoff.eventId != lastModelEvent &&
                            System.currentTimeMillis() >= nextModelAttempt) {
                            val ageMs = System.currentTimeMillis() - handoff.publishedAtMs
                            if (ageMs in -10_000L..300_000L) {
                                NetworkManager.downloadModel(handoff.jobId, cacheDir).fold(
                                    onSuccess = { model ->
                                        lastModelEvent = handoff.eventId
                                        handoffPrefs.edit().putString("last_model_event", handoff.eventId).apply()
                                        startActivity(Intent(this@MainActivity, ModelViewerActivity::class.java)
                                            .putExtra(ModelViewerActivity.EXTRA_MODEL_PATH, model.absolutePath)
                                            .putExtra(ModelViewerActivity.EXTRA_MODEL_ID, handoff.jobId)
                                            .putExtra(ModelViewerActivity.EXTRA_MODEL_NAME, handoff.name))
                                    },
                                    onFailure = {
                                        nextModelAttempt = System.currentTimeMillis() + 5_000
                                        android.widget.Toast.makeText(this@MainActivity, "Model handoff failed", android.widget.Toast.LENGTH_SHORT).show()
                                    }
                                )
                            }
                        }
                        NetworkManager.pendingAtlasRoute()?.let { event ->
                            startActivity(Intent(this@MainActivity, AtlasActivity::class.java)
                                .putExtra(AtlasActivity.EXTRA_ROUTE_EVENT, event.toString()))
                        }
                    }
                    delay(750)
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleBiometricIntent(intent)
    }

    /** When Vesper defers a locked action, it launches us with a reason; confirm then run it. */
    private fun handleBiometricIntent(intent: Intent?) {
        val reason = intent?.getStringExtra("vesper_biometric_reason") ?: return
        val guard = LockGuard(this)
        lifecycleScope.launch {
            val ok = guard.requireFreshConfirmation(this@MainActivity, "Confirm $reason")
            if (ok) {
                // Tell the service to run the stashed action now that we're authenticated.
                val runIntent = Intent(this@MainActivity, VesperService::class.java)
                    .setAction(VesperService.ACTION_PENDING_PHONE_ACTION)
                startService(runIntent)
            } else {
                VesperService.pendingLockedAction = null
            }
        }
    }

    private fun requestPermissions() {
        val needed = mutableListOf(
            Manifest.permission.RECORD_AUDIO,
            Manifest.permission.CALL_PHONE,
            Manifest.permission.READ_CONTACTS,
            Manifest.permission.READ_PHONE_STATE,
            Manifest.permission.READ_CALL_LOG,
            Manifest.permission.ACCESS_COARSE_LOCATION,
            Manifest.permission.ACCESS_FINE_LOCATION,
        )
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.O)
            needed.add(Manifest.permission.ANSWER_PHONE_CALLS)
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.TIRAMISU)
            needed.add(Manifest.permission.POST_NOTIFICATIONS)
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.S)
            needed.add(Manifest.permission.BLUETOOTH_CONNECT)
        val missing = needed.filter {
            ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED
        }
        if (missing.isNotEmpty())
            ActivityCompat.requestPermissions(this, missing.toTypedArray(), PERM_REQUEST)
    }
}
