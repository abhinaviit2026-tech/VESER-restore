package com.hedremo.jarvisremote.context

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.util.Locale
import java.util.concurrent.TimeUnit
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.sqrt

data class NearbyPlaceQuery(
    val query: String,
    val latitude: Double,
    val longitude: Double,
    val radiusMeters: Double = 2_000.0,
    val maxResults: Int = 5,
    val languageCode: String? = null,
    val openNow: Boolean = false,
    val rankByDistance: Boolean = true,
)

data class NearbyPlace(
    val id: String,
    val displayName: String,
    val formattedAddress: String?,
    val latitude: Double,
    val longitude: Double,
    val distanceMeters: Int,
    val primaryType: String?,
    val googleMapsUri: String?,
)

data class NearbyPlacesSearch(
    val query: String,
    val originLatitude: Double,
    val originLongitude: Double,
    val radiusMeters: Double,
    val places: List<NearbyPlace>,
) {
    val nearest: NearbyPlace? get() = places.firstOrNull()

    fun toSpokenText(maxSpokenResults: Int = 3): String {
        if (places.isEmpty()) {
            return "I couldn't find $query within ${formatDistance(radiusMeters.roundToInt())}."
        }
        val shown = places.take(maxSpokenResults.coerceIn(1, places.size))
        val details = shown.mapIndexed { index, place ->
            val prefix = if (index == 0) "Nearest is" else "Then"
            "$prefix ${place.displayName}, ${formatDistance(place.distanceMeters)} away"
        }.joinToString(". ")
        return "$details. Would you like me to start directions to ${shown.first().displayName}?"
    }

    private fun formatDistance(meters: Int): String = Companion.formatDistance(meters)

    private companion object {
        fun formatDistance(meters: Int): String = if (meters < 1_000) {
            "${meters.coerceAtLeast(0)} meters"
        } else {
            String.format(Locale.US, "%.1f kilometers", meters / 1_000.0)
        }
    }
}

/**
 * Minimal client for Places API (New) Text Search. The API key is fetched only when a request is
 * made, is sent in a header, and is never stored or logged by this class.
 */
class NearbyPlacesClient(
    private val apiKeyProvider: suspend () -> String?,
    private val httpClient: OkHttpClient = defaultHttpClient(),
) {

    suspend fun search(query: NearbyPlaceQuery): PocketResult<NearbyPlacesSearch> {
        validate(query)?.let { return PocketResult.Failure(it) }
        val apiKey = try {
            apiKeyProvider()?.trim().orEmpty()
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            return PocketResult.Failure("I couldn't read the Google Places key from secure storage.")
        }
        if (apiKey.isEmpty()) {
            return PocketResult.Unavailable(
                "Nearby search needs a Google Places API key. Add it to secure settings first."
            )
        }

        val requestBody = JSONObject().apply {
            put("textQuery", query.query.trim())
            put("pageSize", (query.maxResults * 3).coerceIn(5, 20))
            put("locationBias", JSONObject().put(
                "circle",
                JSONObject().apply {
                    put("center", JSONObject().apply {
                        put("latitude", query.latitude)
                        put("longitude", query.longitude)
                    })
                    put("radius", query.radiusMeters)
                },
            ))
            query.languageCode?.trim()?.takeIf { it.isNotEmpty() }?.let {
                put("languageCode", it)
            }
            if (query.openNow) put("openNow", true)
            if (query.rankByDistance) put("rankPreference", "DISTANCE")
        }.toString().toRequestBody(JSON_MEDIA_TYPE)

        val request = Request.Builder()
            .url(SEARCH_TEXT_ENDPOINT)
            .post(requestBody)
            .header("X-Goog-Api-Key", apiKey)
            .header("X-Goog-FieldMask", RESPONSE_FIELD_MASK)
            .build()

        return withContext(Dispatchers.IO) {
            try {
                httpClient.newCall(request).execute().use { response ->
                    val body = response.body?.string().orEmpty()
                    if (!response.isSuccessful) {
                        return@withContext httpFailure(response.code)
                    }
                    parseResponse(query, body)
                }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: java.net.SocketTimeoutException) {
                PocketResult.Unavailable("Nearby search timed out. Check the internet connection.")
            } catch (_: java.io.IOException) {
                PocketResult.Unavailable("Nearby search couldn't reach Google Places. Check the internet connection.")
            } catch (_: Exception) {
                PocketResult.Failure("Google Places returned a response I couldn't read.")
            }
        }
    }

    private fun parseResponse(
        query: NearbyPlaceQuery,
        body: String,
    ): PocketResult<NearbyPlacesSearch> {
        val root = JSONObject(body.ifBlank { "{}" })
        val placesJson = root.optJSONArray("places")
        val parsed = buildList {
            if (placesJson != null) {
                for (index in 0 until placesJson.length()) {
                    val place = placesJson.optJSONObject(index) ?: continue
                    val location = place.optJSONObject("location") ?: continue
                    if (!location.has("latitude") || !location.has("longitude")) continue
                    val latitude = location.optDouble("latitude", Double.NaN)
                    val longitude = location.optDouble("longitude", Double.NaN)
                    if (!latitude.isFinite() || !longitude.isFinite()) continue
                    val distance = haversineMeters(
                        query.latitude,
                        query.longitude,
                        latitude,
                        longitude,
                    ).roundToInt()
                    // Text Search uses a location bias rather than a hard circle restriction.
                    if (distance > query.radiusMeters.roundToInt()) continue

                    val displayName = place.optJSONObject("displayName")
                        ?.optString("text")
                        ?.trim()
                        .orEmpty()
                    if (displayName.isEmpty()) continue
                    add(
                        NearbyPlace(
                            id = place.optString("id"),
                            displayName = displayName,
                            formattedAddress = place.optString("formattedAddress")
                                .trim()
                                .takeIf { it.isNotEmpty() },
                            latitude = latitude,
                            longitude = longitude,
                            distanceMeters = distance,
                            primaryType = place.optJSONObject("primaryTypeDisplayName")
                                ?.optString("text")
                                ?.trim()
                                ?.takeIf { it.isNotEmpty() },
                            googleMapsUri = place.optString("googleMapsUri")
                                .trim()
                                .takeIf { it.isNotEmpty() },
                        )
                    )
                }
            }
        }.sortedBy { it.distanceMeters }.take(query.maxResults)

        val search = NearbyPlacesSearch(
            query = query.query.trim(),
            originLatitude = query.latitude,
            originLongitude = query.longitude,
            radiusMeters = query.radiusMeters,
            places = parsed,
        )
        return if (parsed.isEmpty()) {
            PocketResult.Unavailable(search.toSpokenText())
        } else {
            PocketResult.Success(search, search.toSpokenText())
        }
    }

    private fun httpFailure(code: Int): PocketResult<Nothing> {
        val message = when (code) {
            401, 403 -> "Google Places rejected the request. Check the API key, API restrictions, and that Places API (New) is enabled."
            429 -> "The Google Places quota is exhausted. Try again later or check the API quota."
            in 500..599 -> "Google Places is temporarily unavailable. Try again shortly."
            else -> "Google Places rejected the nearby search with HTTP $code. Check the search parameters."
        }
        return PocketResult.Failure(message)
    }

    private fun validate(query: NearbyPlaceQuery): String? = when {
        query.query.isBlank() -> "Tell me what kind of nearby place to search for."
        !query.latitude.isFinite() || query.latitude !in -90.0..90.0 ->
            "The current latitude is invalid, so I can't run nearby search."
        !query.longitude.isFinite() || query.longitude !in -180.0..180.0 ->
            "The current longitude is invalid, so I can't run nearby search."
        !query.radiusMeters.isFinite() || query.radiusMeters !in 50.0..50_000.0 ->
            "Nearby search radius must be between 50 meters and 50 kilometers."
        query.maxResults !in 1..20 -> "Nearby search can return between 1 and 20 places."
        else -> null
    }

    private fun haversineMeters(
        fromLatitude: Double,
        fromLongitude: Double,
        toLatitude: Double,
        toLongitude: Double,
    ): Double {
        val lat1 = Math.toRadians(fromLatitude)
        val lat2 = Math.toRadians(toLatitude)
        val deltaLat = lat2 - lat1
        val deltaLon = Math.toRadians(toLongitude - fromLongitude)
        val a = sin(deltaLat / 2) * sin(deltaLat / 2) +
            cos(lat1) * cos(lat2) * sin(deltaLon / 2) * sin(deltaLon / 2)
        return EARTH_RADIUS_METERS * 2 * atan2(sqrt(a), sqrt(1 - a))
    }

    private companion object {
        const val SEARCH_TEXT_ENDPOINT = "https://places.googleapis.com/v1/places:searchText"
        const val RESPONSE_FIELD_MASK =
            "places.id,places.displayName,places.formattedAddress,places.location," +
                "places.primaryTypeDisplayName,places.googleMapsUri"
        const val EARTH_RADIUS_METERS = 6_371_000.0
        val JSON_MEDIA_TYPE = "application/json; charset=utf-8".toMediaType()

        fun defaultHttpClient(): OkHttpClient = OkHttpClient.Builder()
            .connectTimeout(10, TimeUnit.SECONDS)
            .readTimeout(15, TimeUnit.SECONDS)
            .writeTimeout(10, TimeUnit.SECONDS)
            .build()
    }
}
