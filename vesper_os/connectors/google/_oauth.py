"""Shared Google OAuth — one credential for the whole Workspace suite.

The user runs the consent flow once (a browser window opens), the resulting
token is cached at ``runtime/tokens/google.json`` via the
:class:`~vesper_os.config.secrets.SecretStore`, and every Google service
(Gmail, Drive, Docs, Sheets, Calendar, Tasks) builds its client off the same
:class:`google.oauth2.credentials.Credentials`, auto-refreshing as needed.

Setup the user does once:
  1. Create an OAuth *Desktop app* client in Google Cloud Console.
  2. Download the client-secret JSON.
  3. Save it at ``runtime/tokens/google_client_secret.json`` (or point
     ``VESPER_GOOGLE_CLIENT_SECRET_FILE`` at it).
  4. First time a Google tool runs (or run ``GoogleAuth.login()``), consent in
     the browser. The token is cached thereafter.
"""

from __future__ import annotations

import logging

log = logging.getLogger("vesper_os.google.oauth")

SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/tasks",
]


class GoogleAuth:
    def __init__(self, secrets, connector_name: str = "google"):
        self.secrets = secrets
        self.connector_name = connector_name
        self._creds = None
        self._service_cache: dict[tuple[str, str], object] = {}

    # ── credential lifecycle ──────────────────────────────────────────────────
    def available(self) -> tuple[bool, str]:
        """Whether we can authenticate (token cached or client secret present)."""
        if self.secrets.load_oauth(self.connector_name):
            return True, "token cached"
        if self.secrets.client_secret_path(self.connector_name).exists():
            return True, "client secret present (consent needed on first use)"
        return False, ("no Google credentials: save an OAuth client secret to "
                       f"{self.secrets.client_secret_path(self.connector_name)}")

    def credentials(self, *, interactive: bool = True):
        if self._creds and getattr(self._creds, "valid", False):
            return self._creds
        try:
            from google.oauth2.credentials import Credentials
            from google.auth.transport.requests import Request
        except ImportError as e:
            raise RuntimeError(
                "google-auth not installed; run "
                "`pip install google-api-python-client google-auth google-auth-oauthlib`"
            ) from e

        creds = None
        cached = self.secrets.load_oauth(self.connector_name)
        if cached:
            creds = Credentials.from_authorized_user_info(cached, SCOPES)

        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                self._persist(creds)
            except Exception as e:  # noqa: BLE001
                log.warning("token refresh failed (%s); re-consent needed", e)
                creds = None

        if not creds or not creds.valid:
            if not interactive:
                raise RuntimeError("Google credentials missing/expired and interactive=False")
            creds = self._run_consent_flow()
            self._persist(creds)

        self._creds = creds
        return creds

    def _run_consent_flow(self):
        from google_auth_oauthlib.flow import InstalledAppFlow

        secret_path = self.secrets.client_secret_path(self.connector_name)
        if not secret_path.exists():
            raise RuntimeError(
                f"OAuth client secret not found at {secret_path}. Download a Desktop "
                "app client secret from Google Cloud Console and save it there."
            )
        flow = InstalledAppFlow.from_client_secrets_file(str(secret_path), SCOPES)
        # Opens a browser; falls back to console if no browser is available.
        try:
            return flow.run_local_server(port=0)
        except Exception:  # noqa: BLE001
            return flow.run_console()

    def _persist(self, creds) -> None:
        try:
            self.secrets.save_oauth(self.connector_name, _creds_to_dict(creds))
        except Exception as e:  # noqa: BLE001
            log.warning("could not cache Google token: %s", e)

    # ── service builder ────────────────────────────────────────────────────────
    def service(self, api: str, version: str):
        key = (api, version)
        if key in self._service_cache:
            return self._service_cache[key]
        from googleapiclient.discovery import build

        svc = build(api, version, credentials=self.credentials(), cache_discovery=False)
        self._service_cache[key] = svc
        return svc


def _creds_to_dict(creds) -> dict:
    return {
        "token": creds.token,
        "refresh_token": creds.refresh_token,
        "token_uri": creds.token_uri,
        "client_id": creds.client_id,
        "client_secret": creds.client_secret,
        "scopes": list(creds.scopes or SCOPES),
    }
