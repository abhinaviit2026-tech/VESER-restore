package com.hedremo.jarvisremote.context

import android.Manifest
import android.annotation.SuppressLint
import android.app.ActivityManager
import android.content.Context
import android.content.pm.PackageManager
import android.location.Criteria
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Build
import android.os.Bundle
import android.os.CancellationSignal
import android.os.Looper
import android.os.SystemClock
import androidx.annotation.RequiresApi
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeoutOrNull
import kotlin.coroutines.resume
import kotlin.math.roundToInt

data class PocketLocation(
    val latitude: Double,
    val longitude: Double,
    val accuracyMeters: Float?,
    val observedAtMillis: Long,
    val provider: String,
    val fromCachedFix: Boolean,
)

/** Platform-only current-location reader; no Play Services dependency is required. */
class CurrentLocationReader(context: Context) {

    private val appContext = context.applicationContext
    private val locationManager = appContext.getSystemService(Context.LOCATION_SERVICE)
        as? LocationManager

    @SuppressLint("MissingPermission")
    suspend fun getCurrentLocation(
        maxCachedAgeMillis: Long = DEFAULT_MAX_CACHED_AGE_MS,
        timeoutMillis: Long = DEFAULT_TIMEOUT_MS,
    ): PocketResult<PocketLocation> {
        if (maxCachedAgeMillis < 0 || timeoutMillis <= 0) {
            return PocketResult.Failure("Location age and timeout settings must be positive.")
        }
        locationPermissionResult()?.let { return it }
        val manager = locationManager
            ?: return PocketResult.Unavailable("Location services aren't available on this phone.")
        if (!manager.isLocationUsable()) {
            return PocketResult.Unavailable(
                "Phone location is off. Turn on Location so I can search nearby or check the route."
            )
        }

        val hasFineLocation = hasPermission(Manifest.permission.ACCESS_FINE_LOCATION)
        val provider = manager.bestEnabledProvider(hasFineLocation)
            ?: return PocketResult.Unavailable(
                "No enabled location provider is available. Turn on precise or network location."
            )

        val cached = manager.freshestLastKnownLocation()
        if (cached != null && cached.ageMillis() <= maxCachedAgeMillis) {
            return cached.toPocketResult(fromCachedFix = true)
        }

        val current = try {
            withTimeoutOrNull(timeoutMillis) {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    manager.awaitCurrentLocation(provider)
                } else {
                    manager.awaitSingleUpdate(provider)
                }
            }
        } catch (_: SecurityException) {
            return backgroundLocationBlockedResult()
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            null
        }

        if (current == null) {
            val staleAge = cached?.ageMillis()
            val staleText = staleAge?.let { " The last fix is ${formatAge(it)} old." }.orEmpty()
            return PocketResult.Unavailable(
                "I couldn't get a fresh location within ${formatAge(timeoutMillis)}.$staleText"
            )
        }
        return current.toPocketResult(fromCachedFix = false)
    }

    private fun locationPermissionResult(): PocketResult.PermissionRequired? {
        val hasForeground = hasPermission(Manifest.permission.ACCESS_FINE_LOCATION) ||
            hasPermission(Manifest.permission.ACCESS_COARSE_LOCATION)
        if (!hasForeground) {
            return PocketResult.PermissionRequired(
                Manifest.permission.ACCESS_COARSE_LOCATION,
                "I need location permission to search nearby places or check your route.",
            )
        }

        if (
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q &&
            !isProcessForegroundOrForegroundService() &&
            !hasPermission(Manifest.permission.ACCESS_BACKGROUND_LOCATION)
        ) {
            return PocketResult.PermissionRequired(
                Manifest.permission.ACCESS_BACKGROUND_LOCATION,
                "For pocket use, allow Location all the time so I can answer while the app isn't visible.",
            )
        }
        return null
    }

    private fun backgroundLocationBlockedResult(): PocketResult<Nothing> {
        if (
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q &&
            !hasPermission(Manifest.permission.ACCESS_BACKGROUND_LOCATION)
        ) {
            return PocketResult.PermissionRequired(
                Manifest.permission.ACCESS_BACKGROUND_LOCATION,
                "Android blocked the location request. Allow Location all the time for pocket use.",
            )
        }
        return PocketResult.Failure(
            "Android blocked location even though permission is granted. The Vesper foreground " +
                "service must include the location service type."
        )
    }

    private fun hasPermission(permission: String): Boolean =
        ContextCompat.checkSelfPermission(appContext, permission) == PackageManager.PERMISSION_GRANTED

    private fun isProcessForegroundOrForegroundService(): Boolean {
        val info = ActivityManager.RunningAppProcessInfo()
        ActivityManager.getMyMemoryState(info)
        return info.importance <= ActivityManager.RunningAppProcessInfo.IMPORTANCE_FOREGROUND_SERVICE
    }

    private fun LocationManager.isLocationUsable(): Boolean = if (
        Build.VERSION.SDK_INT >= Build.VERSION_CODES.P
    ) {
        isLocationEnabled
    } else {
        runCatching {
            isProviderEnabled(LocationManager.GPS_PROVIDER) ||
                isProviderEnabled(LocationManager.NETWORK_PROVIDER)
        }.getOrDefault(false)
    }

    private fun LocationManager.bestEnabledProvider(hasFineLocation: Boolean): String? {
        val preferredProviders = buildList {
            add(FUSED_PROVIDER)
            add(LocationManager.NETWORK_PROVIDER)
            if (hasFineLocation) add(LocationManager.GPS_PROVIDER)
        }
        preferredProviders.firstOrNull { provider ->
            allProviders.contains(provider) &&
                runCatching { isProviderEnabled(provider) }.getOrDefault(false)
        }?.let { return it }

        val criteria = Criteria().apply {
            accuracy = if (hasFineLocation) Criteria.ACCURACY_FINE else Criteria.ACCURACY_COARSE
            powerRequirement = Criteria.POWER_LOW
        }
        return runCatching { getBestProvider(criteria, true) }.getOrNull()
            ?.takeUnless { it == LocationManager.PASSIVE_PROVIDER }
            ?: allProviders.firstOrNull { provider ->
                provider != LocationManager.PASSIVE_PROVIDER &&
                runCatching { isProviderEnabled(provider) }.getOrDefault(false)
            }
    }

    @SuppressLint("MissingPermission")
    private fun LocationManager.freshestLastKnownLocation(): Location? = allProviders.asSequence()
        .mapNotNull { provider -> runCatching { getLastKnownLocation(provider) }.getOrNull() }
        .filter { it.latitude.isFinite() && it.longitude.isFinite() }
        .minByOrNull { it.ageMillis() }

    @SuppressLint("MissingPermission")
    @RequiresApi(Build.VERSION_CODES.R)
    private suspend fun LocationManager.awaitCurrentLocation(provider: String): Location? =
        suspendCancellableCoroutine { continuation ->
            val cancellation = CancellationSignal()
            continuation.invokeOnCancellation { cancellation.cancel() }
            getCurrentLocation(provider, cancellation, appContext.mainExecutor) { location ->
                if (continuation.isActive) continuation.resume(location)
            }
        }

    @Suppress("DEPRECATION")
    @SuppressLint("MissingPermission")
    private suspend fun LocationManager.awaitSingleUpdate(provider: String): Location? {
        val manager = this
        return suspendCancellableCoroutine { continuation ->
            val listener = object : LocationListener {
                override fun onLocationChanged(location: Location) {
                    runCatching { manager.removeUpdates(this) }
                    if (continuation.isActive) continuation.resume(location)
                }

                override fun onProviderDisabled(disabledProvider: String) {
                    runCatching { manager.removeUpdates(this) }
                    if (continuation.isActive) continuation.resume(null)
                }

                override fun onProviderEnabled(enabledProvider: String) = Unit
                override fun onStatusChanged(provider: String?, status: Int, extras: Bundle?) = Unit
            }
            continuation.invokeOnCancellation { runCatching { manager.removeUpdates(listener) } }
            manager.requestSingleUpdate(provider, listener, Looper.getMainLooper())
        }
    }

    private fun Location.toPocketResult(fromCachedFix: Boolean): PocketResult<PocketLocation> {
        if (!latitude.isFinite() || latitude !in -90.0..90.0 ||
            !longitude.isFinite() || longitude !in -180.0..180.0
        ) {
            return PocketResult.Unavailable("Android returned an invalid location fix.")
        }
        val value = PocketLocation(
            latitude = latitude,
            longitude = longitude,
            accuracyMeters = if (hasAccuracy()) accuracy.coerceAtLeast(0f) else null,
            observedAtMillis = time,
            provider = provider.orEmpty().ifBlank { "Android location" },
            fromCachedFix = fromCachedFix,
        )
        val accuracyText = if (hasAccuracy()) {
            " with about ${accuracy.roundToInt().coerceAtLeast(1)} meter accuracy"
        } else {
            ""
        }
        val cacheText = if (fromCachedFix) " from a recent fix" else ""
        return PocketResult.Success(value, "Current location acquired$cacheText$accuracyText.")
    }

    private fun Location.ageMillis(): Long {
        val elapsedAge = if (elapsedRealtimeNanos > 0L) {
            (SystemClock.elapsedRealtimeNanos() - elapsedRealtimeNanos) / 1_000_000L
        } else {
            Long.MAX_VALUE
        }
        return if (elapsedAge >= 0L && elapsedAge != Long.MAX_VALUE) {
            elapsedAge
        } else {
            (System.currentTimeMillis() - time).coerceAtLeast(0L)
        }
    }

    private fun formatAge(milliseconds: Long): String = when {
        milliseconds < 1_000L -> "less than a second"
        milliseconds < 60_000L -> "${milliseconds / 1_000L} seconds"
        else -> "${milliseconds / 60_000L} minutes"
    }

    private companion object {
        const val FUSED_PROVIDER = "fused"
        const val DEFAULT_MAX_CACHED_AGE_MS = 60_000L
        const val DEFAULT_TIMEOUT_MS = 10_000L
    }
}
