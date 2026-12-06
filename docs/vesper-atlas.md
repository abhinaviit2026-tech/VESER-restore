# VESPER Atlas

Atlas uses [MapLibre GL JS](https://github.com/maplibre/maplibre-gl-js) on the desktop, [MapLibre Native](https://github.com/maplibre/maplibre-native) on Android, [OpenFreeMap](https://github.com/hyperknot/openfreemap) tiles, [Photon](https://github.com/komoot/photon) place search, and [Valhalla](https://github.com/valhalla/valhalla) routing. There is no mandatory Google Maps key.

## Run

`launch.bat` starts the existing VESPER services and Atlas on port **8771**. The desktop dock has an **Atlas Maps** item. In the original React Android app at `JarvisRemote2 open **Work → Atlas Maps**. Pair in **Work → PC Connect → Connection** using the code from desktop VESPER. Allow Windows firewall access to ports 5000 (commands and model files), 8766 (screen stream), and 8771 (Atlas). Build the original APK with `npm run build:web` and `.\gradlew.bat :app:assembleDebug --no-problems-report`.

The default Photon and Valhalla endpoints are community demonstrations for private development. Their capacity and uptime are not guaranteed. Before broader use, run your own services and set `VESPER_PHOTON_URL` and `VESPER_VALHALLA_URL` in the VESPER environment, for example `http://127.0.0.1:2322` and `http://127.0.0.1:8002`. Follow the upstream [Photon setup](https://github.com/komoot/photon) and [Valhalla Docker setup](https://github.com/valhalla/valhalla/blob/master/docker/README.md). Use a regional OSM extract instead of a planet import for local development. Docker is not installed in this workspace, so local Photon and Valhalla containers were not started here.

## Device sync and permission

The phone opens an authenticated Atlas WebSocket on port 8771. Desktop route sends target a specific paired device. If it is offline, Atlas delivers the latest queued route on reconnect. The phone shares GPS only after **Share live location: ON** is pressed and Android location permission is granted. Closing Atlas or pressing **OFF** clears the server's live location. The server keeps only in-memory coordinates and drops them on disconnect; it does not save a continuous GPS history. The desktop shows a marker only while a device is sharing.

Saved places can be added from either Atlas UI and appear on both devices through the authenticated shared store. Either device can delete a saved place. Only locations the user explicitly saves are written to disk.

Remote access through a single tunnel to port 5000 does not forward Atlas and screen streaming automatically. For remote use, expose ports 8766 and 8771 through an authenticated HTTPS/WSS tunnel or VPN. The current Android URL derivation assumes a shared host with those ports available.

## Model handoff and Instagram

After a DesignForge job finishes, say **“VESPER display this model on my Android screen.”** The shared PC bridge writes a one-minute handoff event. The paired Android app checks for it while open, downloads that job's authenticated GLB, and displays it in an offline Three.js viewer bundled in the APK. Only completed model jobs can be downloaded.

The Android Voice screen now has **IG Start**, **IG Status**, and **IG Stop** controls. Type an exact `@username` in the command field before **IG Start**, or use the single contact already saved in VESPER Automation. The commands go to the same persistent PC Instagram worker as desktop voice commands. Spoken phrases beginning **“Hey VESPER, start Instagram agent @username”** keep the remainder of the command instead of becoming a wake-only request.

## Checks

- `python -m pytest tests/test_atlas_mobile_sync.py -q` repeats paired-device auth, location stop, route delivery, reconnect and authenticated GLB handoff checks three times.
- `cd cursor; npm run build` builds the desktop Atlas page.
- `cd JarvisRemote2; .\gradlew.bat :app:assembleDebug` builds the native Android app.
- Actual GPS, WebGL and audio behavior still requires a connected Android device. `adb devices` showed none during implementation.

## Current limits

Atlas currently supports 2D maps, 3D buildings where the tile style includes heights, Photon search, Valhalla route preview and turns, three travel modes, saved places, live opt-in GPS, and PC-to-phone route delivery. Continuous background navigation, spoken turn prompts, offline tile downloads, traffic, geofences and automatic rerouting are not implemented. Public demo routing is suitable for evaluation only.
