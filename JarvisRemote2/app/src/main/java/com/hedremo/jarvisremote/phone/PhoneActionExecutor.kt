package com.hedremo.jarvisremote.phone

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.provider.MediaStore
import android.telecom.TelecomManager
import androidx.core.content.ContextCompat

/**
 * Dispatches parsed voice intents to concrete Android APIs. Uses ACTION_DIAL (not ACTION_CALL)
 * so the dangerous CALL_PHONE permission is never needed — the user taps the final call button.
 * WhatsApp sending is delegated to the accessibility service (added in Phase 4).
 *
 * Actions that require the phone to be unlocked are gated by the caller via LockGuard; when the
 * device is locked the caller shows a BiometricPrompt before invoking these.
 */
class PhoneActionExecutor(private val context: Context) {

    sealed interface Result {
        data class Success(val message: String) : Result
        data class Failure(val reason: String) : Result
    }

    fun openApp(appName: String): Result {
        val pm = context.packageManager
        val target = appName.trim().lowercase()
        if (target.isBlank()) return Result.Failure("Name the app to open.")

        val knownPackage = when (target) {
            "insta", "instagram" -> "com.instagram.android"
            "wa", "whatsapp", "whats app" -> "com.whatsapp"
            "maps", "google maps" -> "com.google.android.apps.maps"
            "play store", "google play", "google play store" -> "com.android.vending"
            "spotify" -> "com.spotify.music"
            else -> target.takeIf { PACKAGE_NAME.matches(it) }
        }
        val knownLaunch = knownPackage?.let(pm::getLaunchIntentForPackage)
        if (knownLaunch != null) return raiseApp(knownLaunch, appName.trim())

        val launchables = pm.queryIntentActivities(
            Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0
        )
        val matches = launchables.map { info ->
            info.loadLabel(pm).toString() to info.activityInfo.packageName
        }.distinctBy { it.second }.filter { it.first.contains(target, ignoreCase = true) }
        val exact = matches.filter { it.first.equals(target, ignoreCase = true) }
        val selected = (exact.ifEmpty { matches }).singleOrNull()
            ?: return Result.Failure(if (matches.isEmpty()) "No installed app matched $appName."
                else "Several installed apps match $appName. Say the exact app name.")
        val launch = pm.getLaunchIntentForPackage(selected.second)
            ?: return Result.Failure("${selected.first} could not be launched.")
        return raiseApp(launch, selected.first)
    }

    private fun raiseApp(launch: Intent, label: String): Result {
        launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED)
        return try {
            context.startActivity(launch)
            Result.Success("Requested Android to open $label.")
        } catch (_: SecurityException) {
            Result.Failure("Android blocked opening $label from the background.")
        } catch (_: android.content.ActivityNotFoundException) {
            Result.Failure("$label is unavailable.")
        }
    }

    private companion object {
        val PACKAGE_NAME = Regex("[a-z][a-z0-9_]*(\\.[a-z][a-z0-9_]*)+")
    }

    /**
     * Places a call. [number] should already be resolved (from ContactBook). If CALL_PHONE is
     * granted it dials directly (ACTION_CALL); otherwise it falls back to ACTION_DIAL so the user
     * taps the green button. [displayName] is just for the spoken confirmation.
     */
    fun placeCall(number: String, displayName: String = number): Result {
        if (number.isBlank()) {
            return Result.Failure("I don't have a number for $displayName. Save it in Contacts first.")
        }
        val hasCallPerm = ContextCompat.checkSelfPermission(
            context, Manifest.permission.CALL_PHONE
        ) == PackageManager.PERMISSION_GRANTED

        val uri = Uri.parse("tel:${Uri.encode(number)}")
        if (hasCallPerm) {
            val telecom = context.getSystemService(Context.TELECOM_SERVICE) as? TelecomManager
            if (telecom != null) {
                try {
                    telecom.placeCall(uri, Bundle())
                    return Result.Success("Calling $displayName.")
                } catch (_: SecurityException) {
                    // Fall through to the dialer so Android can surface the required permission.
                } catch (_: Exception) {
                    // Vendor telecom implementations can reject background calls; use intent fallback.
                }
            }
        }

        val action = if (hasCallPerm) Intent.ACTION_CALL else Intent.ACTION_DIAL
        val intent = Intent(action, uri)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        return try {
            context.startActivity(intent)
            if (hasCallPerm) Result.Success("Calling $displayName.")
            else Result.Success("Opening the dialer for $displayName — tap call. (Grant phone permission to let me dial directly.)")
        } catch (e: SecurityException) {
            Result.Failure("I need phone-call permission to dial $displayName.")
        } catch (e: Exception) {
            Result.Failure("Couldn't start the call: ${e.message}")
        }
    }

    fun openPlayStore(query: String): Result {
        if (query.isBlank()) return Result.Failure("Name the app to download.")
        val target = if (Regex("^[a-zA-Z_][a-zA-Z0-9_]*(\\.[a-zA-Z_][a-zA-Z0-9_]*)+$").matches(query)) {
            "details?id=${Uri.encode(query)}"
        } else "search?q=${Uri.encode(query)}&c=apps"
        return try {
            context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("market://$target"))
                .setPackage("com.android.vending").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            Result.Success("Google Play opened for $query. Review the listing and tap Install.")
        } catch (_: android.content.ActivityNotFoundException) {
            Result.Failure("Google Play is unavailable on this phone.")
        }
    }

    fun playMusic(query: String, app: String = ""): Result {
        val pm = context.packageManager

        // 1) Try the standard "play from search" intent (Spotify/YT Music/etc. handle it).
        val searchIntent = Intent(MediaStore.INTENT_ACTION_MEDIA_PLAY_FROM_SEARCH).apply {
            if (app.equals("spotify", ignoreCase = true)) setPackage("com.spotify.music")
            putExtra(MediaStore.EXTRA_MEDIA_FOCUS, "vnd.android.cursor.item/*")
            putExtra("query", query)
            putExtra(android.app.SearchManager.QUERY, query)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        if (searchIntent.resolveActivity(pm) != null) {
            return try {
                context.startActivity(searchIntent)
                Result.Success("Requested $query in ${if (app.equals("spotify", true)) "Spotify" else "your music app"}.")
            } catch (e: Exception) { Result.Failure("Music app error: ${e.message}") }
        }

        // 2) Fallback: open Spotify search directly if installed.
        val spotify = Intent(Intent.ACTION_VIEW,
            Uri.parse("spotify:search:${Uri.encode(query)}")).apply {
            setPackage("com.spotify.music")
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        if (spotify.resolveActivity(pm) != null) {
            return try {
                context.startActivity(spotify)
                Result.Success("Searching Spotify for $query.")
            } catch (e: Exception) { Result.Failure("Spotify error: ${e.message}") }
        }

        if (app.equals("spotify", ignoreCase = true)) return Result.Failure("Spotify is unavailable on this phone.")

        // 3) Last resort: YouTube Music / YouTube search via web link.
        val yt = Intent(Intent.ACTION_VIEW,
            Uri.parse("https://music.youtube.com/search?q=${Uri.encode(query)}"))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        return try {
            context.startActivity(yt)
            Result.Success("Searching for $query.")
        } catch (e: Exception) {
            Result.Failure("No music app is installed to play $query.")
        }
    }

    /**
     * Plays a video. If [videoId] is provided (resolved via the YouTube Data API), it opens that
     * EXACT video and starts playing — no results page. Otherwise it falls back to a YouTube search
     * intent (which stops on results).
     */
    fun playVideo(query: String, videoId: String? = null): Result {
        if (!videoId.isNullOrBlank()) {
            // Direct video: vnd.youtube URI auto-plays in the app.
            val direct = Intent(Intent.ACTION_VIEW, Uri.parse("vnd.youtube:$videoId")).apply {
                putExtra("force_fullscreen", true)
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            if (direct.resolveActivity(context.packageManager) != null) {
                return try {
                    context.startActivity(direct)
                    Result.Success("Playing it on YouTube now.")
                } catch (e: Exception) { Result.Failure("YouTube error: ${e.message}") }
            }
            // Browser fallback still plays the exact video.
            val web = Intent(Intent.ACTION_VIEW, Uri.parse("https://www.youtube.com/watch?v=$videoId"))
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            return try {
                context.startActivity(web)
                Result.Success("Playing it on YouTube now.")
            } catch (e: Exception) { Result.Failure("Couldn't open the video.") }
        }

        // No resolved id (no YouTube key) → search intent (may stop on results page).
        val ytApp = Intent(Intent.ACTION_SEARCH).apply {
            setPackage("com.google.android.youtube")
            putExtra("query", query)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        if (ytApp.resolveActivity(context.packageManager) != null) {
            return try {
                context.startActivity(ytApp)
                Result.Success("Searching YouTube for $query. (Add a YouTube API key in Settings so I can play the exact video.)")
            } catch (e: Exception) { Result.Failure("YouTube error: ${e.message}") }
        }
        val web = Intent(Intent.ACTION_VIEW,
            Uri.parse("https://www.youtube.com/results?search_query=${Uri.encode(query)}"))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        return try {
            context.startActivity(web)
            Result.Success("Searching YouTube for $query.")
        } catch (e: Exception) {
            Result.Failure("Couldn't open YouTube for $query.")
        }
    }
}
