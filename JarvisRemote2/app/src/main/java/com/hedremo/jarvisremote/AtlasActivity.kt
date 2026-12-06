package com.hedremo.jarvisremote

import android.Manifest
import android.app.AlertDialog
import android.content.pm.PackageManager
import android.graphics.Color
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Bundle
import android.view.Gravity
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import com.hedremo.jarvisremote.network.NetworkManager
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONArray
import org.json.JSONObject
import org.maplibre.android.MapLibre
import org.maplibre.android.camera.CameraPosition
import org.maplibre.android.geometry.LatLng
import org.maplibre.android.maps.MapView
import org.maplibre.android.maps.MapLibreMap
import org.maplibre.android.annotations.MarkerOptions
import org.maplibre.android.style.layers.LineLayer
import org.maplibre.android.style.layers.FillExtrusionLayer
import org.maplibre.android.style.layers.PropertyFactory.lineColor
import org.maplibre.android.style.layers.PropertyFactory.lineWidth
import org.maplibre.android.style.layers.PropertyFactory.fillExtrusionColor
import org.maplibre.android.style.layers.PropertyFactory.fillExtrusionHeight
import org.maplibre.android.style.layers.PropertyFactory.fillExtrusionOpacity
import org.maplibre.android.style.sources.GeoJsonSource
import org.maplibre.android.style.expressions.Expression
import java.net.URI
import java.util.concurrent.TimeUnit

/** Native MapLibre map, Photon search, Valhalla routes and opt-in device sync. */
class AtlasActivity : AppCompatActivity(), LocationListener {
    companion object { const val EXTRA_ROUTE_EVENT = "atlas_route_event" }
    private lateinit var mapView: MapView
    private var map: MapLibreMap? = null
    private lateinit var search: EditText
    private lateinit var results: LinearLayout
    private lateinit var status: TextView
    private lateinit var shareButton: Button
    private var origin: JSONObject? = null
    private var destination: JSONObject? = null
    private var route: JSONObject? = null
    private var mode = "driving"
    private var threeD = false
    private var sharing = false
    private var syncSocket: WebSocket? = null
    private var active = false
    private val locationManager by lazy { getSystemService(LOCATION_SERVICE) as LocationManager }
    private val client = OkHttpClient.Builder().connectTimeout(5, TimeUnit.SECONDS)
        .readTimeout(10, TimeUnit.SECONDS).build()
    private val atlasUrl: String get() {
        val remote = URI(NetworkManager.baseUrl)
        val host = remote.host ?: throw IllegalStateException("Connect to VESPER first")
        return "${remote.scheme}://$host:8771"
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        MapLibre.getInstance(this)
        val root = FrameLayout(this).apply { setBackgroundColor(Color.rgb(7, 18, 28)) }
        mapView = MapView(this).apply { onCreate(savedInstanceState) }
        root.addView(mapView, FrameLayout.LayoutParams(-1, -1))
        val panel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(18, 18, 18, 18)
            setBackgroundColor(0xee081824.toInt())
        }
        val heading = TextView(this).apply {
            text = "‹  VESPER ATLAS"
            textSize = 19f
            setTextColor(Color.WHITE)
            setOnClickListener { finish() }
        }
        panel.addView(heading)
        panel.addView(Button(this).apply {
            text = "3D buildings: OFF"
            setOnClickListener {
                threeD = !threeD
                text = if (threeD) "3D buildings: ON" else "3D buildings: OFF"
                updateThreeD()
            }
        })
        search = EditText(this).apply {
            hint = "Search destination with Photon"
            setSingleLine(true)
            setTextColor(Color.WHITE)
            setHintTextColor(0xff92aab4.toInt())
        }
        panel.addView(search)
        val searchButton = Button(this).apply {
            text = "Search places"
            setOnClickListener { searchPlaces() }
        }
        panel.addView(searchButton)
        results = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val resultScroll = ScrollView(this).apply { addView(results) }
        panel.addView(resultScroll, LinearLayout.LayoutParams(-1, 0, 1f))
        val useLocation = Button(this).apply {
            text = "Use my location as start"
            setOnClickListener { requestLocation(false) }
        }
        panel.addView(useLocation)
        val modes = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        listOf("driving", "walking", "cycling").forEach { choice ->
            modes.addView(Button(this).apply {
                text = choice.take(4)
                setOnClickListener { mode = choice; status.text = "Mode: $choice" }
            }, LinearLayout.LayoutParams(0, -2, 1f))
        }
        panel.addView(modes)
        panel.addView(Button(this).apply {
            text = "Calculate route"
            setOnClickListener { calculateRoute() }
        })
        val bookmarks = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        bookmarks.addView(Button(this).apply {
            text = "Save place"
            setOnClickListener { promptSavePlace() }
        }, LinearLayout.LayoutParams(0, -2, 1f))
        bookmarks.addView(Button(this).apply {
            text = "Saved places"
            setOnClickListener { loadSavedPlaces() }
        }, LinearLayout.LayoutParams(0, -2, 1f))
        panel.addView(bookmarks)
        shareButton = Button(this).apply {
            text = "Share live location: OFF"
            setOnClickListener { if (sharing) stopSharing() else requestLocation(true) }
        }
        panel.addView(shareButton)
        status = TextView(this).apply {
            text = "Choose a destination. Location sharing is off."
            setTextColor(0xffbbd9e3.toInt())
            textSize = 12f
        }
        panel.addView(status)
        root.addView(panel, FrameLayout.LayoutParams(-1, resources.displayMetrics.heightPixels / 2, Gravity.BOTTOM))
        setContentView(root)
        intent.getStringExtra(EXTRA_ROUTE_EVENT)?.let { raw ->
            runCatching { JSONObject(raw) }.getOrNull()?.let { event ->
                val stops = event.optJSONArray("locations")
                origin = stops?.optJSONObject(0)
                destination = stops?.optJSONObject(1)
                route = event.optJSONObject("route")?.optJSONArray("routes")?.optJSONObject(0)
                status.text = "Route received from VESPER Desktop."
            }
        }
        mapView.getMapAsync { ready ->
            map = ready
            ready.setStyle("https://tiles.openfreemap.org/styles/dark") {
                route?.let { drawRoute(it) }
                updateThreeD()
            }
            ready.cameraPosition = CameraPosition.Builder().target(LatLng(25.5941, 85.1376)).zoom(11.0).build()
        }
    }

    private suspend fun call(path: String, body: JSONObject? = null): JSONObject = withContext(Dispatchers.IO) {
        val builder = Request.Builder().url(atlasUrl + path)
            .header("X-Jarvis-Token", NetworkManager.authToken)
        if (body != null) builder.post(body.toString().toRequestBody("application/json".toMediaType()))
        client.newCall(builder.build()).execute().use { response ->
            val text = response.body?.string() ?: "{}"
            if (!response.isSuccessful) throw IllegalStateException(JSONObject(text).optString("detail", "HTTP ${response.code}"))
            JSONObject(text)
        }
    }

    private fun searchPlaces() {
        val term = search.text.toString().trim()
        if (term.length < 2) return
        status.text = "Searching…"
        lifecycleScope.launch {
            try {
                val found = call("/search?q=" + java.net.URLEncoder.encode(term, "UTF-8")).getJSONArray("places")
                results.removeAllViews()
                for (index in 0 until found.length()) {
                    val place = found.getJSONObject(index)
                    results.addView(Button(this@AtlasActivity).apply {
                        text = place.optString("label", place.optString("name"))
                        setOnClickListener {
                            destination = place
                            results.removeAllViews()
                            status.text = "Destination: ${place.optString("name")}"
                            map?.addMarker(MarkerOptions().position(LatLng(place.getDouble("lat"), place.getDouble("lon"))))
                            map?.cameraPosition = CameraPosition.Builder()
                                .target(LatLng(place.getDouble("lat"), place.getDouble("lon"))).zoom(13.0).build()
                        }
                    })
                }
                if (found.length() == 0) status.text = "No places found."
            } catch (error: Exception) { status.text = "Search unavailable: ${error.message}" }
        }
    }

    private fun calculateRoute() {
        val from = origin ?: return run { status.text = "Choose your start location first." }
        val to = destination ?: return run { status.text = "Search and select a destination." }
        lifecycleScope.launch {
            try {
                val body = JSONObject().put("locations", JSONArray().put(from).put(to)).put("mode", mode)
                val response = call("/route", body)
                val options = response.getJSONArray("routes")
                route = options.getJSONObject(0)
                drawRoute(route!!)
                status.text = "${route!!.optDouble("distance_km")} km · ${Math.round(route!!.optDouble("duration_sec") / 60)} min"
                results.removeAllViews()
                if (options.length() > 1) for (index in 0 until options.length()) {
                    val option = options.getJSONObject(index)
                    results.addView(Button(this@AtlasActivity).apply {
                        text = "Route ${index + 1} · ${option.optDouble("distance_km")} km"
                        setOnClickListener { route = option; drawRoute(option) }
                    })
                }
            } catch (error: Exception) { status.text = "Route unavailable: ${error.message}" }
        }
    }

    private fun promptSavePlace() {
        val place = destination ?: return run { status.text = "Select a destination to save." }
        val name = EditText(this).apply { hint = "Name, such as Home" }
        AlertDialog.Builder(this).setTitle("Save destination").setView(name)
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Save") { _, _ ->
                lifecycleScope.launch {
                    try {
                        call("/saved-places", JSONObject().put("name", name.text.toString())
                            .put("place", place))
                        status.text = "Place saved and synced with VESPER Desktop."
                    } catch (error: Exception) { status.text = "Could not save place: ${error.message}" }
                }
            }.show()
    }

    private fun loadSavedPlaces() {
        lifecycleScope.launch {
            try {
                val places = call("/saved-places").getJSONObject("places")
                results.removeAllViews()
                for (name in places.keys()) {
                    val place = places.getJSONObject(name)
                    results.addView(Button(this@AtlasActivity).apply {
                        text = "$name · ${place.optString("label")}" 
                        setOnClickListener {
                            destination = place
                            results.removeAllViews()
                            status.text = "Destination: $name"
                            map?.cameraPosition = CameraPosition.Builder()
                                .target(LatLng(place.getDouble("lat"), place.getDouble("lon"))).zoom(13.0).build()
                        }
                    })
                }
                if (places.length() == 0) status.text = "No saved places yet."
            } catch (error: Exception) { status.text = "Could not load saved places: ${error.message}" }
        }
    }

    private fun drawRoute(selected: JSONObject) {
        val instance = map ?: return
        instance.getStyle { style ->
            val geometry = selected.optJSONObject("geometry") ?: return@getStyle
            val feature = JSONObject().put("type", "Feature").put("properties", JSONObject()).put("geometry", geometry)
            val existing = style.getSourceAs<GeoJsonSource>("atlas-route")
            if (existing != null) existing.setGeoJson(feature.toString())
            else {
                style.addSource(GeoJsonSource("atlas-route", feature.toString()))
                style.addLayer(LineLayer("atlas-route-line", "atlas-route")
                    .withProperties(lineColor("#5ee9fa"), lineWidth(5f)))
            }
        }
    }

    private fun updateThreeD() {
        val instance = map ?: return
        val current = instance.cameraPosition
        instance.cameraPosition = CameraPosition.Builder(current)
            .tilt(if (threeD) 55.0 else 0.0).build()
        instance.getStyle { style ->
            if (!threeD) {
                if (style.getLayer("atlas-buildings") != null) style.removeLayer("atlas-buildings")
            } else if (style.getLayer("atlas-buildings") == null && style.getSource("openmaptiles") != null) {
                style.addLayer(FillExtrusionLayer("atlas-buildings", "openmaptiles")
                    .withSourceLayer("building")
                    .withProperties(fillExtrusionColor("#3b768a"),
                        fillExtrusionHeight(Expression.coalesce(
                            Expression.toNumber(Expression.get("render_height")),
                            Expression.toNumber(Expression.get("height")), Expression.literal(0))),
                        fillExtrusionOpacity(0.72f)))
            }
        }
    }

    private fun requestLocation(share: Boolean) {
        val fine = ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED
        val coarse = ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED
        if (!fine && !coarse) {
            ActivityCompat.requestPermissions(this, arrayOf(Manifest.permission.ACCESS_FINE_LOCATION,
                Manifest.permission.ACCESS_COARSE_LOCATION), if (share) 701 else 702)
            return
        }
        if (share) {
            sharing = true
            shareButton.text = "Share live location: ON"
            status.text = "Location shared only while Atlas is open."
        }
        try {
            val provider = if (fine && locationManager.isProviderEnabled(LocationManager.GPS_PROVIDER))
                LocationManager.GPS_PROVIDER else LocationManager.NETWORK_PROVIDER
            locationManager.requestLocationUpdates(provider, 5000L, 10f, this)
            locationManager.getLastKnownLocation(provider)?.let { onLocationChanged(it) }
        } catch (error: Exception) { status.text = "GPS unavailable: ${error.message}" }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode in 701..702 && grantResults.any { it == PackageManager.PERMISSION_GRANTED })
            requestLocation(requestCode == 701)
    }

    override fun onLocationChanged(location: Location) {
        origin = JSONObject().put("lat", location.latitude).put("lon", location.longitude)
        map?.cameraPosition = CameraPosition.Builder()
            .target(LatLng(location.latitude, location.longitude)).zoom(14.0).build()
        if (sharing) syncSocket?.send(JSONObject().put("type", "location").put("sharing", true)
            .put("lat", location.latitude).put("lon", location.longitude).toString())
    }

    private fun stopSharing() {
        sharing = false
        locationManager.removeUpdates(this)
        syncSocket?.send("{\"type\":\"stop_sharing\"}")
        shareButton.text = "Share live location: OFF"
        status.text = "Location sharing stopped."
    }

    private fun connectSync() {
        if (NetworkManager.authToken.isBlank()) return
        val url = try { atlasUrl.replaceFirst("http", "ws") + "/ws" } catch (_: Exception) { return }
        syncSocket = client.newWebSocket(Request.Builder().url(url)
            .header("X-Jarvis-Token", NetworkManager.authToken).build(), object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                if (sharing) origin?.let { point ->
                    webSocket.send(JSONObject().put("type", "location").put("sharing", true)
                        .put("lat", point.getDouble("lat")).put("lon", point.getDouble("lon")).toString())
                }
            }
            override fun onMessage(webSocket: WebSocket, text: String) {
                val message = runCatching { JSONObject(text) }.getOrNull() ?: return
                if (message.optString("type") == "route") runOnUiThread {
                    val stops = message.optJSONArray("locations")
                    origin = stops?.optJSONObject(0)
                    destination = stops?.optJSONObject(1)
                    route = message.optJSONObject("route")?.optJSONArray("routes")?.optJSONObject(0)
                    route?.let { drawRoute(it) }
                    status.text = "Route received from VESPER Desktop."
                }
            }
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                runOnUiThread {
                    status.text = "Sync disconnected; reconnecting…"
                    if (active) lifecycleScope.launch { delay(2000); if (active) connectSync() }
                }
            }
        })
    }

    override fun onStart() { super.onStart(); active = true; mapView.onStart(); connectSync() }
    override fun onResume() { super.onResume(); mapView.onResume() }
    override fun onPause() { mapView.onPause(); super.onPause() }
    override fun onStop() {
        active = false
        stopSharing()
        syncSocket?.close(1000, "Atlas closed")
        syncSocket = null
        mapView.onStop()
        super.onStop()
    }
    override fun onLowMemory() { super.onLowMemory(); mapView.onLowMemory() }
    override fun onDestroy() { mapView.onDestroy(); super.onDestroy() }
    override fun onSaveInstanceState(outState: Bundle) { super.onSaveInstanceState(outState); mapView.onSaveInstanceState(outState) }
}
