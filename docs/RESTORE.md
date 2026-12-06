# Restore details

## Source entry points

- Desktop UI `cursor/src/App.jsx`, shared client `cursor/src/vesperSocket.js`, Vite launcher `cursor/scripts/start-vesper-ui.mjs`
- Main Python runtime `vesper.py`, bridge `vesper_bridge.py`, live audio `vesper_live.py`, credentials `vesper_live_client.py`, wake `scripts/vesper_wake_listener.py`
- Planner, registry and executor `vesper_os/core`, connector implementations `vesper_os/connectors`, local communications `vesper_os/communications`
- Companion command server `jarvis_server.py`, streaming `stream_server.py`, routing `atlas_server.py`, Android `JarvisRemote2`
- Developer and user docs live under `docs`, `vesper_os`, `gateway`, and the individual UI projects.

## Dependencies acquired outside this ZIP

| Dependency | Restore path |
| --- | --- |
| Activepieces | Official Git source pinned to `501677becacfcc6dccd967553735c30738ba4d45` by `install.bat`. Its Docker services require a running Docker engine and deployment configuration. |
| OpenHands | Official Git source pinned to `7eb410802717996cf568deb67faee224863219ec`. The installer restores it and its Node dependencies. Runtime configuration follows the upstream checkout. |
| Gmail MCP | Small local source and its npm lock are included. The npm prepare/build step recreates `dist/index.js`. Run `scripts/gmail_mcp_auth.ps1` when your own OAuth configuration is ready. |
| MediaPipe | Downloaded by VESER's gesture code from its configured official model URL. |
| Whisper, PyTorch and browser | Wake model is cached separately. CUDA wheels are pinned through the installer. Playwright installs Chromium. Use the installed Chrome browser for workflows that depend on your Chrome profile. |
| Optional model providers | Blender, licensed Hunyuan/SF3D models and Kaggle workers are configured through the DesignForge guides. Provider access, licenses and model weights are supplied separately. |
| Remote tunnels and Temporal | Install the official ngrok or Cloudflare executable only if using a tunnel. Temporal's local development server requires its official CLI. |
| Android development | Install Android Studio, the Android SDK and a JDK. The Gradle wrapper is included. Generated SDK paths and signing credentials are local. |
| Machine-specific configuration | Supply your own API keys, browser sign-ins, service accounts and optional personal backup data. Apply migrations for a fresh gateway database. |

## Verification after install

Run `launch.bat --check`; then run the real desktop launcher. Verify the desktop render with `scripts/smoke_veser_ui_render.py`, and use the existing voice, wake and Atlas smoke scripts where applicable. Run the Android debug build and pair a physical device to verify its camera, motion, playback or remote features. Test external service integrations with your authorized accounts.

This snapshot is built from source. Passing syntax, archive and dependency-file checks does not establish that a particular account, device or cloud model is available.

## Local credentials

The installer generates a fresh local phone pairing token. Use the Android pairing screen to create a new device connection. For a persistent gateway installation, fill both SECRET_KEY and API_KEY_PEPPER with independently generated random values before the first start, and back them up together with your gateway database. The optional fast YouTube lookup accepts VESPER_YOUTUBE_INNERTUBE_KEY. The browser search path remains available when the key is unset.

The installer recreates identical shared Nexia and SAARTHI image copies from the paths listed in scripts/clean-install/shared-assets.json. The desktop and Android UI assets stay in their app source trees.
