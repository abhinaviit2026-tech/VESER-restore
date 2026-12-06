package com.hedremo.jarvisremote.context

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri

enum class MapsTravelMode(val urlValue: String) {
    DRIVING("driving"),
    WALKING("walking"),
    BICYCLING("bicycling"),
    TWO_WHEELER("two-wheeler"),
    TRANSIT("transit"),
}

data class MapsNavigationRequest(
    val destination: String,
    val travelMode: MapsTravelMode = MapsTravelMode.DRIVING,
    val destinationPlaceId: String? = null,
    val avoidTolls: Boolean = false,
    val avoidHighways: Boolean = false,
    val avoidFerries: Boolean = false,
)

data class MapsNavigationLaunch(
    val destination: String,
    val uri: Uri,
    val openedInGoogleMaps: Boolean,
)

/** Launches Google Maps turn-by-turn navigation using the current device location as origin. */
class GoogleMapsNavigator(context: Context) {

    private val appContext = context.applicationContext

    fun startNavigation(request: MapsNavigationRequest): PocketResult<MapsNavigationLaunch> {
        val destination = request.destination.trim()
        if (destination.isEmpty()) {
            return PocketResult.Failure("Tell me the destination before I start navigation.")
        }

        val uri = buildDirectionsUri(request.copy(destination = destination))
        val mapsIntent = Intent(Intent.ACTION_VIEW, uri).apply {
            setPackage(GOOGLE_MAPS_PACKAGE)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }

        try {
            appContext.startActivity(mapsIntent)
            return PocketResult.Success(
                MapsNavigationLaunch(destination, uri, openedInGoogleMaps = true),
                "Navigation request sent to Google Maps for $destination.",
            )
        } catch (_: ActivityNotFoundException) {
            // Continue to the universal URL without a package so a browser can handle it.
        } catch (_: SecurityException) {
            return PocketResult.Failure(
                "Android blocked Google Maps from opening in the background or while locked. " +
                    "Unlock the phone or bring Vesper to the foreground and try again."
            )
        } catch (_: Exception) {
            // An installed Maps build can still reject an intent; try the documented URL fallback.
        }

        val fallback = Intent(Intent.ACTION_VIEW, uri).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        return try {
            appContext.startActivity(fallback)
            PocketResult.Success(
                MapsNavigationLaunch(destination, uri, openedInGoogleMaps = false),
                "I opened directions for $destination using the available maps or browser app.",
            )
        } catch (_: Exception) {
            PocketResult.Unavailable(
                "I couldn't open Google Maps or a browser for $destination."
            )
        }
    }

    fun buildDirectionsUri(request: MapsNavigationRequest): Uri {
        val builder = Uri.parse(MAPS_DIRECTIONS_URL).buildUpon()
            .appendQueryParameter("api", "1")
            .appendQueryParameter("destination", request.destination.trim())
            .appendQueryParameter("travelmode", request.travelMode.urlValue)
            .appendQueryParameter("dir_action", "navigate")

        request.destinationPlaceId
            ?.trim()
            ?.takeIf { it.isNotEmpty() }
            ?.let { builder.appendQueryParameter("destination_place_id", it) }

        buildList {
            if (request.avoidTolls) add("tolls")
            if (request.avoidHighways) add("highways")
            if (request.avoidFerries) add("ferries")
        }.takeIf { it.isNotEmpty() }
            ?.let { builder.appendQueryParameter("avoid", it.joinToString(",")) }

        return builder.build()
    }

    private companion object {
        const val GOOGLE_MAPS_PACKAGE = "com.google.android.apps.maps"
        const val MAPS_DIRECTIONS_URL = "https://www.google.com/maps/dir/"
    }
}
