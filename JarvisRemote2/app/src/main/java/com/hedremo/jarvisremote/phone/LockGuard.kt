package com.hedremo.jarvisremote.phone

import android.app.KeyguardManager
import android.content.Context
import androidx.biometric.BiometricManager
import androidx.biometric.BiometricPrompt
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity
import kotlin.coroutines.resume
import kotlinx.coroutines.suspendCancellableCoroutine

/**
 * Gate for actions that touch the phone while it may be locked. NEVER stores or replays a PIN/
 * pattern — the only "unlock" path is a fresh BiometricPrompt the user satisfies each time.
 */
class LockGuard(private val context: Context) {

    fun isDeviceLocked(): Boolean {
        val keyguard = context.getSystemService(KeyguardManager::class.java)
        return keyguard?.isDeviceLocked == true
    }

    fun canAuthenticate(): Boolean {
        val bm = BiometricManager.from(context)
        return bm.canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_WEAK or
            BiometricManager.Authenticators.DEVICE_CREDENTIAL) == BiometricManager.BIOMETRIC_SUCCESS
    }

    /**
     * Suspends until the user authenticates (fingerprint/face/device credential) or cancels.
     * Must be called from a FragmentActivity (needed by BiometricPrompt). Returns true on success.
     */
    suspend fun requireFreshConfirmation(activity: FragmentActivity, reason: String): Boolean =
        suspendCancellableCoroutine { cont ->
            val executor = ContextCompat.getMainExecutor(activity)
            val prompt = BiometricPrompt(activity, executor, object : BiometricPrompt.AuthenticationCallback() {
                override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                    if (cont.isActive) cont.resume(true)
                }
                override fun onAuthenticationError(errorCode: Int, errString: CharSequence) {
                    if (cont.isActive) cont.resume(false)
                }
                override fun onAuthenticationFailed() { /* keep prompt open for retry */ }
            })
            val info = BiometricPrompt.PromptInfo.Builder()
                .setTitle("Confirm this phone action")
                .setSubtitle(reason)
                .setAllowedAuthenticators(
                    BiometricManager.Authenticators.BIOMETRIC_WEAK or
                        BiometricManager.Authenticators.DEVICE_CREDENTIAL
                )
                .build()
            prompt.authenticate(info)
        }
}
