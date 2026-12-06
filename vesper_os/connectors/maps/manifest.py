from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(
    name="maps",
    version="1.0.0",
    connector_class="vesper_os.connectors.maps.connector:MapsConnector",
    description="Geocode places, get directions and search nearby with Google Maps.",
    auth="apikey",
    env_vars=["API_KEY"],              # VESPER_MAPS_API_KEY (a Google Maps Platform key)
    pip_requires=["requests"],
    lazy=True,
    tags=["google", "location"],
)
