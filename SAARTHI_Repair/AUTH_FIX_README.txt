1. Run SET_KEY.bat and paste a newly generated key in Notepad. Save and close.
2. Run DIAGNOSE.bat. Confirm AUTH FIX V3 and the last four characters.
3. If REST returns HTTP 401, Google rejected the key before any Live setup. Check the exact bound service account in Google Cloud Credentials and generate a fresh key if needed.
4. If diagnostics pass, run START.bat.
Only .gemini-key is read; inherited environment keys are ignored. No API key included.
Existing graphics, prompts and voice unchanged.
