SAARTHI Live repair
1. Close old START.bat window. Extract this archive into a new folder.
2. Rotate the exposed key at https://aistudio.google.com/apikey. Put the new key alone in a local file named .gemini-key (no .txt extension), or enter it when prompted.
3. Run DIAGNOSE.bat to test model access and the actual Live setup. No camera or mic input is sent.
4. Run START.bat to open the app. If Google closes the connection, the UI and terminal now report the actual close reason, when provided, and whether setup succeeded.
No API key included. The existing graphics, voice, and system prompt are preserved.

Recheck version: explicitly pasted key takes priority over any old environment variable or .gemini-key file. The last four characters are displayed. DIAGNOSE checks model-list authentication independently, then the minimal Live setup and full SAARTHI setup. A 401/403 from the model list is an authentication/authorization blocker, not a humanoid bug. No keys are included in this archive.
