package com.hedremo.jarvisremote.context

/** Joins permission-aware current location with the Places REST search. */
class NearbyPlaceFinder(
    private val locationReader: CurrentLocationReader,
    private val placesClient: NearbyPlacesClient,
) {

    suspend fun searchFromCurrentLocation(
        textQuery: String,
        radiusMeters: Double = 2_000.0,
        maxResults: Int = 5,
        languageCode: String? = null,
        openNow: Boolean = false,
    ): PocketResult<NearbyPlacesSearch> {
        return when (val location = locationReader.getCurrentLocation()) {
            is PocketResult.Success -> placesClient.search(
                NearbyPlaceQuery(
                    query = textQuery,
                    latitude = location.value.latitude,
                    longitude = location.value.longitude,
                    radiusMeters = radiusMeters,
                    maxResults = maxResults,
                    languageCode = languageCode,
                    openNow = openNow,
                )
            )
            is PocketResult.PermissionRequired -> location
            is PocketResult.Unavailable -> location
            is PocketResult.Failure -> location
        }
    }
}
