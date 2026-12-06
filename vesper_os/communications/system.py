"""Small durable multi-agent core used by the communications connector.

This deliberately uses SQLite plus a bounded thread pool instead of requiring
Redis/Celery.  It keeps the voice loop responsive, survives restarts, and is
safe to run with no third-party credentials configured.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Callable
from urllib import error, parse, request

from vesper_os.config import SecretStore, Settings


class EventType(StrEnum):
    TASK_CREATED = "TASK_CREATED"
    TASK_STARTED = "TASK_STARTED"
    MESSAGE_RECEIVED = "MESSAGE_RECEIVED"
    MESSAGE_SENT = "MESSAGE_SENT"
    TASK_PROGRESS = "TASK_PROGRESS"
    TASK_COMPLETED = "TASK_COMPLETED"
    TASK_FAILED = "TASK_FAILED"
    TASK_CANCELLED = "TASK_CANCELLED"
    AUTHENTICATION_REQUIRED = "AUTHENTICATION_REQUIRED"
    USER_APPROVAL_REQUIRED = "USER_APPROVAL_REQUIRED"


class MetaOAuthExchangeError(RuntimeError):
    """Redacted token-exchange failure suitable for server logs and UI errors."""


@dataclass(frozen=True)
class CommunicationConfig:
    short_delay: float = 4.0
    long_delay: float = 5.0
    long_threshold: int = 120
    max_agents: int = 5
    max_messages: int = 30
    task_timeout: int = 3600

    @classmethod
    def from_env(cls) -> "CommunicationConfig":
        def number(name: str, default: float) -> float:
            try:
                return float(os.getenv(name, str(default)))
            except ValueError:
                return default
        return cls(number("SHORT_MESSAGE_DELAY_SECONDS", 4), number("LONG_MESSAGE_DELAY_SECONDS", 5),
                   int(number("LONG_MESSAGE_THRESHOLD", 120)), int(number("MAX_CONCURRENT_AGENTS", 5)),
                   int(number("MAX_AGENT_MESSAGES", 30)), int(number("AGENT_TASK_TIMEOUT_SECONDS", 3600)))


class CommunicationStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        with self._db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS communication_tasks (
              id TEXT PRIMARY KEY, platform TEXT NOT NULL, recipient TEXT NOT NULL,
              objective TEXT NOT NULL, mode TEXT NOT NULL, status TEXT NOT NULL,
              authorized INTEGER NOT NULL, messages INTEGER NOT NULL DEFAULT 0,
              created REAL NOT NULL, updated REAL NOT NULL, error TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS communication_events (
              id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT, type TEXT NOT NULL,
              payload TEXT NOT NULL, created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS communication_sessions (
              platform TEXT NOT NULL, contact_id TEXT NOT NULL, history TEXT NOT NULL,
              updated REAL NOT NULL, PRIMARY KEY(platform, contact_id));
            CREATE TABLE IF NOT EXISTS communication_dedup (
              platform TEXT NOT NULL, event_id TEXT NOT NULL, created REAL NOT NULL,
              PRIMARY KEY(platform, event_id));
            CREATE TABLE IF NOT EXISTS communication_oauth_states (
              state TEXT PRIMARY KEY, provider TEXT NOT NULL, expires REAL NOT NULL);
            """)

    def _db(self):
        return sqlite3.connect(self.path, timeout=10)

    def event(self, event_type: EventType, task_id: str = "", **payload: Any) -> None:
        with self.lock, self._db() as db:
            db.execute("INSERT INTO communication_events(task_id,type,payload,created) VALUES(?,?,?,?)",
                       (task_id, event_type, json.dumps(payload), time.time()))

    def create_task(self, platform: str, recipient: str, objective: str, mode: str, authorized: bool) -> dict:
        task_id, now = uuid.uuid4().hex, time.time()
        row = {"id": task_id, "platform": platform, "recipient": recipient, "objective": objective,
               "mode": mode, "status": "queued", "authorized": bool(authorized), "messages": 0,
               "created": now, "updated": now, "error": ""}
        with self.lock, self._db() as db:
            # Do not create overlapping autonomous tasks for the same recipient/objective.
            found = db.execute("SELECT id FROM communication_tasks WHERE platform=? AND recipient=? AND objective=? AND status IN ('queued','running','waiting')",
                               (platform, recipient, objective)).fetchone()
            if found:
                raise ValueError(f"duplicate active task: {found[0]}")
            db.execute("INSERT INTO communication_tasks VALUES(?,?,?,?,?,?,?,?,?,?,?)", tuple(row.values()))
        self.event(EventType.TASK_CREATED, task_id, platform=platform, recipient=recipient, mode=mode)
        return row

    def task(self, task_id: str) -> dict | None:
        with self.lock, self._db() as db:
            row = db.execute("SELECT id,platform,recipient,objective,mode,status,authorized,messages,created,updated,error FROM communication_tasks WHERE id=?", (task_id,)).fetchone()
        return dict(zip(("id","platform","recipient","objective","mode","status","authorized","messages","created","updated","error"), row)) if row else None

    def list_tasks(self, active_only: bool = True) -> list[dict]:
        sql = "SELECT id,platform,recipient,objective,mode,status,authorized,messages,created,updated,error FROM communication_tasks"
        if active_only: sql += " WHERE status IN ('queued','running','waiting','paused')"
        with self.lock, self._db() as db: rows = db.execute(sql + " ORDER BY updated DESC").fetchall()
        keys = ("id","platform","recipient","objective","mode","status","authorized","messages","created","updated","error")
        return [dict(zip(keys, r)) for r in rows]

    def update_task(self, task_id: str, status: str, error: str = "") -> None:
        with self.lock, self._db() as db:
            db.execute("UPDATE communication_tasks SET status=?, error=?, updated=? WHERE id=? AND (status!='cancelled' OR ?='cancelled')", (status, error, time.time(), task_id, status))

    def seen_webhook(self, platform: str, event_id: str) -> bool:
        with self.lock, self._db() as db:
            try:
                db.execute("INSERT INTO communication_dedup(platform,event_id,created) VALUES(?,?,?)", (platform, event_id, time.time()))
                return False
            except sqlite3.IntegrityError:
                return True

    def append_message(self, platform: str, contact_id: str, role: str, text: str) -> None:
        with self.lock, self._db() as db:
            old = db.execute("SELECT history FROM communication_sessions WHERE platform=? AND contact_id=?", (platform, contact_id)).fetchone()
            history = json.loads(old[0]) if old else []
            history.append({"role": role, "text": text[:8000], "at": time.time()})
            history = history[-100:]
            db.execute("INSERT OR REPLACE INTO communication_sessions(platform,contact_id,history,updated) VALUES(?,?,?,?)",
                       (platform, contact_id, json.dumps(history), time.time()))

    def events(self) -> list[dict]:
        with self.lock, self._db() as db:
            rows = db.execute("SELECT task_id,type,payload FROM communication_events ORDER BY id").fetchall()
        return [{"task_id": task_id, "type": event_type, "payload": json.loads(payload)}
                for task_id, event_type, payload in rows]

    def create_oauth_state(self, provider: str, ttl_seconds: int = 600) -> str:
        state = uuid.uuid4().hex
        with self.lock, self._db() as db:
            db.execute("DELETE FROM communication_oauth_states WHERE expires<?", (time.time(),))
            db.execute("INSERT INTO communication_oauth_states(state,provider,expires) VALUES(?,?,?)", (state, provider, time.time() + ttl_seconds))
        return state

    def consume_oauth_state(self, provider: str, state: str) -> bool:
        with self.lock, self._db() as db:
            row = db.execute("SELECT expires FROM communication_oauth_states WHERE state=? AND provider=?", (state, provider)).fetchone()
            db.execute("DELETE FROM communication_oauth_states WHERE state=?", (state,))
        return bool(row and row[0] >= time.time())


class CommunicationSystem:
    # Graph's conversations edge can occasionally stall without returning a
    # Meta error. Keep failures bounded and retry only transport/transient HTTP
    # failures; permission errors must remain immediately visible to callers.
    META_REQUEST_TIMEOUT_SECONDS = 12
    META_GET_ATTEMPTS = 2

    """Thread-safe task manager and official API adapter boundary."""
    def __init__(self, root: Path | None = None, *, config: CommunicationConfig | None = None,
                 send_impl: Callable[[str, str, str], dict] | None = None, secrets: SecretStore | None = None):
        base = root or Path(__file__).resolve().parents[2] / "runtime"
        self.config = config or CommunicationConfig.from_env()
        self.store = CommunicationStore(base / "communication_agents.sqlite")
        self.secrets = secrets or SecretStore(Settings().load())
        self.pool = ThreadPoolExecutor(max_workers=max(1, self.config.max_agents), thread_name_prefix="vesper-agent")
        self._send_impl = send_impl or self._official_send
        self._timers: dict[str, threading.Timer] = {}
        self._next_send_at: dict[tuple[str, str], float] = {}
        self._lock = threading.RLock()

    @staticmethod
    def _env(name: str) -> str:
        return os.getenv(name, "").strip()

    def _meta_graph_version(self) -> str:
        """Return a supported Graph API version, never an unversioned URL."""
        configured = self._env("META_GRAPH_API_VERSION")
        if re.fullmatch(r"v\d+\.\d+", configured):
            return configured
        return "v27.0"

    def instagram_connection(self) -> dict:
        profile = self.secrets.load_oauth("instagram") or {}
        if profile.get("access_token") and profile.get("account_id"):
            missing = profile.get("missing_messaging_permissions", [])
            return {"connected": True, "account_id": profile["account_id"], "username": profile.get("username", "unknown"), "page_id": profile.get("page_id", ""), "messaging_ready": bool(profile.get("page_access_token") and profile.get("page_id") and not missing), "missing_messaging_permissions": missing, "connected_at": profile.get("connected_at", 0)}
        return {"connected": False, "detail": "Instagram Professional account is not connected."}

    def refresh_instagram_page_access(self) -> dict:
        """Migrate an existing Unified Login profile to Page-token messaging."""
        profile = self.secrets.load_oauth("instagram") or {}
        token, account_id = profile.get("access_token", ""), profile.get("account_id", "")
        if not token or not account_id:
            raise RuntimeError("Instagram Professional account is not connected")
        page = self._resolve_linked_instagram_page(str(token), str(account_id))
        missing = self._instagram_page_messaging_missing_permissions(page["access_token"])
        profile.update({"page_id": page["id"], "page_access_token": page["access_token"], "missing_messaging_permissions": missing, "page_connected_at": time.time()})
        self.secrets.save_oauth("instagram", profile)
        return {"connected": True, "messaging_ready": not missing, "missing_messaging_permissions": missing, "username": profile.get("username", "unknown")}

    def instagram_authorization_url(self) -> str:
        app_id = self._env("INSTAGRAM_APP_ID")
        config_id = self._env("INSTAGRAM_UNIFIED_LOGIN_CONFIG_ID")
        redirect_uri = self._env("INSTAGRAM_OAUTH_REDIRECT_URI")
        if not redirect_uri and self._env("WEBHOOK_BASE_URL"):
            redirect_uri = self._env("WEBHOOK_BASE_URL").rstrip("/") + "/oauth/instagram/callback"
        if not app_id or not config_id or not redirect_uri.startswith(("https://", "http://localhost")):
            raise RuntimeError("set INSTAGRAM_APP_ID, INSTAGRAM_UNIFIED_LOGIN_CONFIG_ID, and INSTAGRAM_OAUTH_REDIRECT_URI")
        state = self.store.create_oauth_state("instagram")
        # Facebook Login for Business owns the permission set in its configured
        # Unified Login configuration. Never append legacy Instagram scopes.
        return "https://www.facebook.com/dialog/oauth?" + parse.urlencode({"client_id": app_id, "redirect_uri": redirect_uri,
                                               "config_id": config_id, "response_type": "code",
                                               "override_default_response_type": "true", "state": state})

    def complete_instagram_authorization(self, code: str, state: str) -> dict:
        if not code or not self.store.consume_oauth_state("instagram", state):
            raise PermissionError("OAuth state is missing, expired, or invalid")
        app_id, secret = self._env("INSTAGRAM_APP_ID"), self._env("INSTAGRAM_APP_SECRET")
        redirect_uri = self._env("INSTAGRAM_OAUTH_REDIRECT_URI")
        if not redirect_uri and self._env("WEBHOOK_BASE_URL"):
            redirect_uri = self._env("WEBHOOK_BASE_URL").rstrip("/") + "/oauth/instagram/callback"
        if not app_id or not secret or not redirect_uri:
            raise RuntimeError("Instagram OAuth configuration is incomplete")
        version = self._meta_graph_version()
        token_url = f"https://graph.facebook.com/{version}/oauth/access_token"
        exchange = parse.urlencode({"client_id": app_id, "client_secret": secret,
                                    "redirect_uri": redirect_uri, "code": code})
        try:
            token_data = self._json_request(request.Request(token_url + "?" + exchange))
        except error.HTTPError as exc:
            raise self._safe_meta_oauth_error(exc) from exc
        token = str(token_data.get("access_token", ""))
        if not token:
            raise RuntimeError("Instagram OAuth response did not include an access token")
        asset = self._resolve_instagram_business_asset(token_data, token, app_id, secret)
        page = self._resolve_linked_instagram_page(token, asset["id"])
        missing = self._instagram_page_messaging_missing_permissions(page["access_token"])
        profile = {"access_token": token, "account_id": asset["id"], "username": asset.get("username") or asset.get("name") or "unknown", "page_id": page["id"], "page_access_token": page["access_token"], "missing_messaging_permissions": missing, "connected_at": time.time(), "token_type": token_data.get("token_type", "system_user")}
        self.secrets.save_oauth("instagram", profile)
        return {"connected": True, "account_id": profile["account_id"], "username": profile["username"]}

    def _resolve_instagram_business_asset(self, token_data: dict, token: str, app_id: str, app_secret: str) -> dict:
        """Discover one authorized Instagram business asset from Unified Login."""
        graph = "https://graph.facebook.com"
        version = self._meta_graph_version()
        assets: list[dict] = []
        for key in ("instagram_business_assets", "instagram_business_accounts", "instagram_profiles"):
            value = token_data.get(key, [])
            if isinstance(value, dict): value = value.get("data", [value])
            if isinstance(value, list): assets.extend(x for x in value if isinstance(x, dict))
        business_ids = []
        for key in ("business_id", "business_manager_id"):
            if token_data.get(key): business_ids.append(str(token_data[key]))
        business = token_data.get("business")
        if isinstance(business, dict) and business.get("id"): business_ids.append(str(business["id"]))
        # Facebook Login for Business can return a Business Integration System
        # User token with no business_id in the token response. /me/businesses
        # is a Facebook-user edge and returns HTTP 400 for that token class.
        # Inspect the token with this app's credential and use its authorized
        # asset targets (or system-user assigned Instagram accounts) instead.
        if not assets and not business_ids:
            debug_data = self._meta_get(
                f"{graph}/debug_token",
                {"input_token": token, "access_token": f"{app_id}|{app_secret}"},
                "token inspection",
            ).get("data", {})
            if not isinstance(debug_data, dict) or not debug_data.get("is_valid"):
                raise RuntimeError("Meta returned an invalid Unified Login system-user token")
            asset_ids: list[str] = []
            profile_id = debug_data.get("profile_id")
            if profile_id:
                asset_ids.append(str(profile_id))
            for scope in debug_data.get("granular_scopes", []):
                if isinstance(scope, dict):
                    asset_ids.extend(str(item) for item in scope.get("target_ids", []) if item)
            user_id = debug_data.get("user_id")
            if user_id:
                assigned = self._meta_get(
                    f"{graph}/{version}/{user_id}/assigned_instagram_accounts",
                    {"access_token": token, "fields": "id,username,name"},
                    "system-user Instagram account discovery",
                )
                assets.extend(item for item in assigned.get("data", []) if isinstance(item, dict))
            for asset_id in dict.fromkeys(asset_ids):
                detail = self._meta_get(
                    f"{graph}/{version}/{asset_id}",
                    {"access_token": token, "fields": "id,ig_user_id,ig_username,username,name"},
                    "authorized Instagram asset lookup",
                )
                if detail.get("ig_user_id"):
                    assets.append({"id": detail["ig_user_id"], "username": detail.get("ig_username", ""), "name": detail.get("name", "")})
                elif detail.get("id"):
                    assets.append(detail)
        if not business_ids:
            # This is only a compatibility fallback for a normal Facebook user
            # token; system-user tokens are resolved above.
            if not assets:
                businesses = self._meta_get(f"{graph}/{version}/me/businesses", {"access_token": token, "fields": "id,name"}, "Facebook-user business discovery")
                business_ids.extend(str(item["id"]) for item in businesses.get("data", []) if item.get("id"))
        for business_id in dict.fromkeys(business_ids):
            for edge in ("owned_instagram_assets", "client_instagram_assets"):
                try:
                    data = self._meta_get(f"{graph}/{version}/{business_id}/{edge}", {"access_token": token, "fields": "id,username,name"}, f"{edge} discovery")
                except Exception:
                    # A system user may only have one of these business-asset
                    # relationships. Continue with the authorized edge.
                    continue
                assets.extend(x for x in data.get("data", []) if isinstance(x, dict))
        unique = {str(item.get("id")): item for item in assets if item.get("id")}
        if len(unique) != 1:
            if not unique: raise RuntimeError("Unified Login completed but no authorized Instagram business asset was returned")
            raise RuntimeError("Unified Login returned multiple Instagram assets; select an asset before connecting")
        asset = next(iter(unique.values()))
        if not asset.get("username"):
            detail = self._meta_get(f"{graph}/{version}/{asset['id']}", {"access_token": token, "fields": "id,username,name"}, "Instagram username lookup")
            asset.update(detail)
        return {"id": str(asset["id"]), "username": str(asset.get("username") or ""), "name": str(asset.get("name") or "")}

    def _resolve_linked_instagram_page(self, system_token: str, instagram_account_id: str) -> dict:
        """Get the linked Page and its Page token for Instagram Messaging.

        Meta's Instagram Conversations API is a Page endpoint: system-token
        discovery is only the first step. The Page access token is returned by
        /me/accounts when the configuration grants pages_read_engagement.
        """
        graph, version = "https://graph.facebook.com", self._meta_graph_version()
        data = self._meta_get(
            f"{graph}/{version}/me/accounts",
            {"access_token": system_token, "fields": "id,name,access_token,instagram_business_account{id,username}"},
            "linked Facebook Page discovery",
        )
        pages = []
        for page in data.get("data", []):
            if not isinstance(page, dict):
                continue
            instagram = page.get("instagram_business_account", {})
            if isinstance(instagram, dict) and str(instagram.get("id", "")) == str(instagram_account_id) and page.get("id") and page.get("access_token"):
                pages.append(page)
        if len(pages) != 1:
            raise RuntimeError(
                "Meta did not return exactly one linked Facebook Page access token for this Instagram account. "
                "Grant pages_read_engagement, pages_manage_metadata, and pages_messaging in the Unified Login configuration, "
                "assign the system user the Page MESSAGING task, and include the linked Page as an asset."
            )
        return {"id": str(pages[0]["id"]), "access_token": str(pages[0]["access_token"])}

    def _instagram_page_messaging_missing_permissions(self, page_token: str) -> list[str]:
        """Return missing Meta permissions without persisting or logging a token."""
        required = {"pages_read_engagement", "pages_manage_metadata", "pages_messaging", "instagram_basic", "instagram_manage_messages"}
        app_id, secret = self._env("INSTAGRAM_APP_ID"), self._env("INSTAGRAM_APP_SECRET")
        if not app_id or not secret:
            return sorted(required)
        data = self._meta_get("https://graph.facebook.com/debug_token", {"input_token": page_token, "access_token": f"{app_id}|{secret}"}, "Page token inspection").get("data", {})
        if not isinstance(data, dict) or not data.get("is_valid"):
            return sorted(required)
        return sorted(required - {str(scope) for scope in data.get("scopes", [])})

    def instagram_conversations(self, limit: int = 25) -> list[dict]:
        """Read eligible Instagram conversations through the linked Page API."""
        profile = self.secrets.load_oauth("instagram") or {}
        page_id, page_token = profile.get("page_id", ""), profile.get("page_access_token", "")
        if not page_id or not page_token:
            raise RuntimeError("Instagram Messaging needs a linked Facebook Page access token; reconnect after granting the Page messaging permissions.")
        data = self._meta_get(
            f"https://graph.facebook.com/{self._meta_graph_version()}/{page_id}/conversations",
            {"access_token": page_token, "platform": "INSTAGRAM", "fields": "id", "limit": str(max(1, min(limit, 100)))},
            "Instagram Page conversations retrieval",
        )
        return [item for item in data.get("data", []) if isinstance(item, dict)]

    def _meta_get(self, endpoint: str, params: dict[str, str], operation: str) -> dict:
        url = endpoint + "?" + parse.urlencode(params)
        for attempt in range(self.META_GET_ATTEMPTS):
            try:
                return self._json_request(request.Request(url))
            except error.HTTPError as exc:
                # Meta explicitly advises retrying rate limits and temporary
                # server faults. Do not retry permission/authentication errors.
                if exc.code not in {408, 429, 500, 502, 503, 504} or attempt == self.META_GET_ATTEMPTS - 1:
                    raise self._safe_meta_oauth_error(exc, operation) from exc
            except (TimeoutError, error.URLError) as exc:
                if attempt == self.META_GET_ATTEMPTS - 1:
                    raise RuntimeError(f"Meta {operation} timed out after {self.META_GET_ATTEMPTS} attempts") from exc
            time.sleep(0.5 * (2 ** attempt))

    @classmethod
    def _json_request(cls, req: request.Request) -> dict:
        with request.urlopen(req, timeout=cls.META_REQUEST_TIMEOUT_SECONDS) as response:
            data = json.loads(response.read().decode())
        if not isinstance(data, dict):
            raise RuntimeError("unexpected API response")
        return data

    @staticmethod
    def _safe_meta_oauth_error(exc: error.HTTPError, operation: str = "token exchange") -> MetaOAuthExchangeError:
        """Expose Meta's stable error metadata, never query values or secrets."""
        try:
            payload = json.loads(exc.read().decode("utf-8", errors="replace"))
        except Exception:  # noqa: BLE001
            payload = {}
        detail = payload.get("error", {}) if isinstance(payload, dict) else {}
        if not isinstance(detail, dict):
            detail = {}
        meta_code = detail.get("code", "unknown")
        subcode = detail.get("error_subcode")
        error_type = str(detail.get("type", "OAuthException"))[:80]
        # Meta error messages do not need request URL values; do not echo a
        # message that accidentally includes an authorization code or token.
        message = str(detail.get("message", "Meta rejected the token exchange"))
        if any(marker in message.lower() for marker in ("access_token=", "code=", "client_secret")):
            message = "Meta rejected the token exchange"
        suffix = f", subcode {subcode}" if subcode is not None else ""
        return MetaOAuthExchangeError(
            f"Meta {operation} failed (HTTP {exc.code}, {error_type} {meta_code}{suffix}): {message[:240]}"
        )

    def configured(self, platform: str) -> tuple[bool, str]:
        if platform == "whatsapp":
            fields = ("WHATSAPP_ACCESS_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_VERIFY_TOKEN")
        elif platform == "instagram":
            connection = self.instagram_connection()
            if connection["connected"] and connection["messaging_ready"]:
                return True, f"Instagram connected as @{connection['username']}"
            if connection["connected"]:
                missing = ", ".join(connection.get("missing_messaging_permissions", [])) or "a verified Page access token"
                return False, f"Instagram OAuth is connected but Page messaging access is missing: {missing}. Refresh authorization after granting it."
            fields = ("INSTAGRAM_ACCESS_TOKEN", "INSTAGRAM_ACCOUNT_ID", "INSTAGRAM_VERIFY_TOKEN")
        elif platform == "gmail":
            token = Path(__file__).resolve().parents[1] / "runtime" / "tokens" / "google.json"
            return token.exists(), ("Google OAuth token cached" if token.exists() else "Gmail OAuth consent required")
        else: return False, "unknown platform"
        missing = [name for name in fields if not os.getenv(name)]
        return (not missing, "configured" if not missing else "missing " + ", ".join(missing))

    def create_task(self, platform: str, recipient: str, objective: str, mode: str = "hybrid", authorized: bool = False) -> dict:
        if platform not in {"whatsapp", "instagram", "gmail"}: raise ValueError("unsupported platform")
        if mode not in {"manual", "hybrid", "autonomous"}: raise ValueError("invalid mode")
        if mode == "autonomous" and not authorized: raise PermissionError("explicit authorization is required for autonomous conversations")
        row = self.store.create_task(platform, recipient, objective, mode, authorized)
        self.pool.submit(self._run_task, row["id"])
        return row

    def _run_task(self, task_id: str) -> None:
        task = self.store.task(task_id)
        if not task or task["status"] == "cancelled": return
        ok, message = self.configured(task["platform"])
        if not ok:
            self.store.update_task(task_id, "waiting", message)
            self.store.event(EventType.AUTHENTICATION_REQUIRED, task_id, platform=task["platform"], reason=message)
            return
        self.store.update_task(task_id, "waiting")
        self.store.event(EventType.TASK_STARTED, task_id, platform=task["platform"], recipient=task["recipient"])

    def set_status(self, task_id: str, status: str) -> dict:
        if status not in {"paused", "queued", "cancelled", "completed"}: raise ValueError("invalid status")
        task = self.store.task(task_id)
        if not task: raise ValueError("task not found")
        self.store.update_task(task_id, status)
        event = EventType.TASK_CANCELLED if status == "cancelled" else EventType.TASK_COMPLETED if status == "completed" else EventType.TASK_PROGRESS
        self.store.event(event, task_id, status=status)
        if status == "queued": self.pool.submit(self._run_task, task_id)
        return self.store.task(task_id) or task

    def schedule_send(self, platform: str, recipient: str, message: str, *, confirmed: bool, task_id: str = "") -> dict:
        if not confirmed:
            self.store.event(EventType.USER_APPROVAL_REQUIRED, task_id, platform=platform, recipient=recipient)
            return {"state": "approval_required", "message": "Reply is ready. Say confirm/send to authorize it."}
        if not message.strip(): raise ValueError("message is empty")
        if task_id:
            task = self.store.task(task_id)
            if not task or task["status"] in {"cancelled", "paused"}: raise PermissionError("task is not active")
            if task["recipient"] != recipient or task["platform"] != platform: raise PermissionError("recipient is outside the task scope")
        ok, reason = self.configured(platform)
        if not ok: raise RuntimeError(reason)
        delay = self.config.short_delay if len(message) <= self.config.long_threshold else self.config.long_delay
        token = uuid.uuid4().hex
        # Serialize messages for one conversation while allowing other contacts
        # to progress independently.
        with self._lock:
            key, now = (platform, recipient), time.monotonic()
            due_at = max(now, self._next_send_at.get(key, now)) + delay
            self._next_send_at[key] = due_at
        timer = threading.Timer(max(0.0, due_at - time.monotonic()), self._deliver, args=(token, platform, recipient, message, task_id))
        timer.daemon = True
        with self._lock: self._timers[token] = timer
        timer.start()
        return {"state": "scheduled", "id": token, "delay_seconds": delay}

    def _deliver(self, token: str, platform: str, recipient: str, message: str, task_id: str) -> None:
        with self._lock: self._timers.pop(token, None)
        try:
            if task_id and (not (task := self.store.task(task_id)) or task["status"] != "waiting"):
                return
            result = self._send_impl(platform, recipient, message)
            self.store.append_message(platform, recipient, "assistant", message)
            self.store.event(EventType.MESSAGE_SENT, task_id, platform=platform, recipient=recipient, result=result)
        except Exception as exc: self.store.event(EventType.TASK_FAILED, task_id, error=str(exc))

    def receive_webhook(self, platform: str, event_id: str, contact_id: str, text: str) -> bool:
        if self.store.seen_webhook(platform, event_id): return False
        self.store.append_message(platform, contact_id, "contact", text)
        self.store.event(EventType.MESSAGE_RECEIVED, platform=platform, contact_id=contact_id)
        return True

    @staticmethod
    def verify_meta_signature(raw: bytes, signature: str, secret: str) -> bool:
        expected = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        return bool(secret) and hmac.compare_digest(expected, signature or "")

    def _official_send(self, platform: str, recipient: str, message: str) -> dict:
        if platform == "gmail": raise RuntimeError("Gmail delivery uses the existing Google OAuth connector")
        if platform == "whatsapp":
            url = f"https://graph.facebook.com/v21.0/{os.environ['WHATSAPP_PHONE_NUMBER_ID']}/messages"
            payload = {"messaging_product": "whatsapp", "to": recipient, "type": "text", "text": {"body": message}}
            token = os.environ["WHATSAPP_ACCESS_TOKEN"]
        else:
            profile = self.secrets.load_oauth("instagram") or {}
            page_id = profile.get("page_id")
            page_token = profile.get("page_access_token")
            if not page_id or not page_token:
                raise RuntimeError("Instagram Messaging requires a linked Facebook Page access token")
            url = f"https://graph.facebook.com/{self._meta_graph_version()}/{page_id}/messages"
            payload = {"recipient": {"id": recipient}, "message": {"text": message}}
            token = page_token
        req = request.Request(url, data=json.dumps(payload).encode(), headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, method="POST")
        with request.urlopen(req, timeout=20) as response: return json.loads(response.read().decode())
