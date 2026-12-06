from vesper_os.core.manifest import Manifest

# A single Google connector fronts the whole Workspace suite (Gmail, Drive,
# Docs, Sheets, Calendar, Tasks) behind ONE shared OAuth credential, so the user
# consents once and every Google tool is unlocked.
MANIFEST = Manifest(
    name="google",
    version="1.0.0",
    connector_class="vesper_os.connectors.google.connector:GoogleConnector",
    description="Gmail, Drive, Docs, Sheets, Calendar and Tasks via one OAuth login.",
    auth="oauth",
    env_vars=["CLIENT_SECRET_FILE"],   # path to the OAuth client secrets JSON (optional override)
    oauth_scopes=[
        "https://www.googleapis.com/auth/gmail.modify",
        "https://www.googleapis.com/auth/gmail.send",
        "https://www.googleapis.com/auth/drive",
        "https://www.googleapis.com/auth/documents",
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/calendar",
        "https://www.googleapis.com/auth/tasks",
    ],
    pip_requires=[
        "google-api-python-client",
        "google-auth",
        "google-auth-oauthlib",
    ],
    lazy=True,
    tags=["google", "productivity", "email", "calendar"],
)
