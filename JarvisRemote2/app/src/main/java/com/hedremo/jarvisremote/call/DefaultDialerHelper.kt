package com.hedremo.jarvisremote.call

import android.app.Activity
import android.app.role.RoleManager
import android.content.Context
import android.content.Intent
import android.os.Build
import android.telecom.TelecomManager
import android.util.Log

/**
 * Helps the app request the default dialer/phone role, which is required for
 * InCallService to receive call events.
 *
 * On API 29+ uses RoleManager.ROLE_DIALER.
 * On older APIs uses TelecomManager default dialer intent.
 */
object DefaultDialerHelper {
    private const val TAG = "DefaultDialerHelper"
    const val REQUEST_CODE_DEFAULT_DIALER = 9001

    fun isDefaultDialer(context: Context): Boolean {
        val telecom = context.getSystemService(Context.TELECOM_SERVICE) as? TelecomManager
        return telecom?.defaultDialerPackage == context.packageName
    }

    /**
     * Launch the system UI asking the user to make Vesper the default phone app.
     * Returns true if the intent was launched, false if it couldn't be.
     */
    fun requestDefaultDialer(activity: Activity): Boolean {
        return try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                val roleManager = activity.getSystemService(Context.ROLE_SERVICE) as? RoleManager
                if (roleManager != null && roleManager.isRoleAvailable(RoleManager.ROLE_DIALER)) {
                    if (!roleManager.isRoleHeld(RoleManager.ROLE_DIALER)) {
                        val intent = roleManager.createRequestRoleIntent(RoleManager.ROLE_DIALER)
                        activity.startActivityForResult(intent, REQUEST_CODE_DEFAULT_DIALER)
                        true
                    } else {
                        Log.i(TAG, "Already default dialer")
                        false
                    }
                } else {
                    requestLegacyDefaultDialer(activity)
                }
            } else {
                requestLegacyDefaultDialer(activity)
            }
        } catch (e: Exception) {
            Log.e(TAG, "Failed to request default dialer role", e)
            false
        }
    }

    private fun requestLegacyDefaultDialer(activity: Activity): Boolean {
        val intent = Intent(TelecomManager.ACTION_CHANGE_DEFAULT_DIALER).apply {
            putExtra(TelecomManager.EXTRA_CHANGE_DEFAULT_DIALER_PACKAGE_NAME, activity.packageName)
        }
        return try {
            activity.startActivityForResult(intent, REQUEST_CODE_DEFAULT_DIALER)
            true
        } catch (e: Exception) {
            Log.e(TAG, "Legacy default dialer request failed", e)
            false
        }
    }
}
