SAARTHI — CLEAN UI / WHITE VOICE ENERGY UPDATE

1. Stop the current SAARTHI server.
2. Extract APPLY_UI_UPDATE.bat and patch_ui.py directly into your existing SAARTHI folder (where START.bat, index.html and live.js are).
3. Double-click APPLY_UI_UPDATE.bat. Wait for PASS.
4. Run your existing START.bat and refresh Chrome with Ctrl+F5.

Settings: gear button or S; F toggles fullscreen. The main view hides old headers, telemetry and panels. Start/Stop and active camera/mic status remain accessible. The white face energy uses actual playback amplitude and spectral energy, not microphone volume. No changes to your Gemini key, backend or system prompt.

This patch checks the source anchors before modifying either file; if it reports PATCH NOT APPLIED, retain your current files and provide index.html and live.js for adapting the update. Original files are backed up as index.html.before-clean-ui and live.js.before-clean-ui. To undo, stop the server and copy the backup files over index.html and live.js.

Validated against the distributed Auth Fix source. JavaScript syntax checked; local browser WebGL is unavailable in the build environment, so live rendering and Gemini audio behavior have not been tested here.
