"""Controls for the paired Android assistant's linked web accounts."""

import re
import subprocess
import threading
import time
from contextlib import closing
import sqlite3

from vesper_os.communications import instagram_browser as ig, mobile_contacts as contacts

ACTIONS = {"web_status", "open_login", "confirm_login", "nickname", "history",
           "begin", "end", "message"}
WEEK = 7 * 24 * 60 * 60
_login_lock = threading.Lock()
_whatsapp_login = None
_instagram_login = None
_whatsapp_manual_driver = None


def _connection():
    contacts.DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(contacts.DB)
    db.execute("CREATE TABLE IF NOT EXISTS web_authorizations (platform TEXT PRIMARY KEY, renewed REAL NOT NULL)")
    return db


def authorized_until(platform):
    with closing(_connection()) as db:
        row = db.execute("SELECT renewed FROM web_authorizations WHERE platform=?", (platform,)).fetchone()
        return row[0] + WEEK if row else 0


def _renew(platform):
    with closing(_connection()) as db, db:
        db.execute("INSERT OR REPLACE INTO web_authorizations VALUES (?,?)", (platform, time.time()))


def _whatsapp(backend):
    if backend is None:
        raise RuntimeError("Start VESER on the PC first.")
    return backend.wa


def _login_whatsapp(agent):
    global _whatsapp_manual_driver
    with agent._driver_lock:
        if agent.driver:
            agent.driver.quit()
            agent.driver = None
        agent._bound_visible_tab = None
        agent.init(False)
        _whatsapp_manual_driver = agent.driver


def _open_login(platform, backend):
    global _whatsapp_login, _instagram_login
    with _login_lock:
        if platform == "instagram":
            if _instagram_login and _instagram_login.poll() is None:
                return
            if any(job["status"] in {"queued", "running"} for job in ig.status()):
                raise RuntimeError("Stop the active Instagram chat before opening login.")
            _instagram_login = subprocess.Popen(
                [str(ig.PYTHON), "-m", "vesper_os.communications.instagram_browser", "mobile-login"],
                cwd=ig.ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        else:
            if _whatsapp_login and _whatsapp_login.is_alive():
                return
            agent = _whatsapp(backend)
            if agent._auto_contacts:
                raise RuntimeError("Stop the active WhatsApp chat before opening login.")
            _whatsapp_login = threading.Thread(target=_login_whatsapp, args=(agent,), daemon=True)
            _whatsapp_login.start()


def handle(platform, action, contact, message, options, backend):
    if action == "open_login":
        _open_login(platform, backend)
        return f"Opened {platform.title()} login on the PC. Complete sign-in there, then confirm here."
    if action == "web_status":
        days_left = (authorized_until(platform) - time.time()) / 86400
        if days_left <= 0:
            return f"{platform.title()} needs sign-in confirmation. Renew every seven days."
        return f"{platform.title()} sign-in confirmation expires in {days_left:.1f} days."
    if action == "confirm_login":
        if platform == "instagram":
            if not ig.read_inbox(mode="session"):
                raise RuntimeError("Instagram sign-in is incomplete.")
            ig.LOGIN_MARKER.touch()
        else:
            agent = _whatsapp(backend)
            if not agent.is_ready() and not agent.init(True):
                raise RuntimeError("WhatsApp Web sign-in is incomplete. Scan the QR code on the PC.")
            with agent._driver_lock:
                if agent.driver and agent.driver is _whatsapp_manual_driver:
                    agent.driver.quit()
                    agent.driver = None
                if not agent.is_ready() and not agent.init(True):
                    raise RuntimeError("WhatsApp Web did not reconnect in hidden mode.")
        _renew(platform)
        if platform == "instagram" and _instagram_login and _instagram_login.poll() is None:
            try:
                _instagram_login.wait(timeout=12)
            except subprocess.TimeoutExpired:
                raise RuntimeError("Instagram is signed in. Close the PC sign-in window before starting coverage.")
        return f"{platform.title()} browser sign-in verified for seven days."

    exact = contacts.resolve(platform, contact) if contact else ""
    if action == "end":
        if platform == "whatsapp":
            return _whatsapp(backend).stop_auto_reply(exact)
        if exact:
            exact = ig.resolve_contact(exact)
        jobs = [job for job in ig.status() if not job["visible"] and job["continuous"]
                and job["status"] in {"queued", "running"} and (not exact or job["recipient"] == exact.lower())]
        for job in jobs:
            ig.cancel(job["id"])
        return f"Stopped {len(jobs)} Instagram background chats."
    remaining = authorized_until(platform) - time.time()
    if remaining <= 0:
        raise RuntimeError(f"Confirm {platform.title()} login in Vesper Settings first.")
    if platform == "instagram":
        exact = ig.resolve_contact(exact)
        if not re.fullmatch(r"[a-z0-9._]{1,30}", exact):
            raise ValueError("Use the exact Instagram username or a saved nickname.")
    if action == "nickname":
        if platform == "whatsapp":
            exact = contacts.save_whatsapp_chat(_whatsapp(backend), exact)
        else:
            ig.read_inbox(exact, mode="history", snapshot={"limit": 1})
            contacts.save(platform, [exact])
        contacts.save_nickname(platform, exact, message)
        return f"Saved {message} as an alternate name for {exact}."
    if action == "history":
        limit = max(1, min(int(options.get("limit", 20)), 100))
        older = max(0, min(int(options.get("older", 0)), 300))
        if platform == "instagram":
            rows = ig.read_inbox(exact, mode="history", snapshot={"limit": limit, "older": older})
            return "\n".join(f"{row['sender']}: {row['text']}" for row in rows) or "No readable messages in this page."
        agent = _whatsapp(backend)
        if not agent.is_ready() and not agent.init(True):
            raise RuntimeError("WhatsApp Web requires login on the PC.")
        return agent.read_messages(exact, limit, older=older)
    if action == "begin":
        minutes = int(options.get("duration_minutes") or 0)
        if not 0 <= minutes <= 1440:
            raise ValueError("Duration must be between 1 and 1,440 minutes, or omit it to run until stopped.")
        seconds = min(remaining, minutes * 60) if minutes else remaining
        if platform == "instagram":
            job = ig.activate(exact, "Cover this conversation as VESPER while the owner is away",
                              authorized=True, continuous=True, expires_at=time.time() + seconds)
            return f"Instagram @{exact} queued for background coverage ({job['status']})."
        agent = _whatsapp(backend)
        if not agent.is_ready() and not agent.init(True):
            raise RuntimeError("WhatsApp Web requires login on the PC.")
        exact = contacts.save_whatsapp_chat(agent, exact)
        ok, detail = agent.start_auto_reply(exact, seconds / 60, authorize_saved=True, wait_for_new=True)
        if not ok:
            raise RuntimeError(detail)
        return detail
    if action != "message":
        raise ValueError("Unsupported messaging action.")
    if platform == "instagram":
        result = ig.send_dm(exact, message)
        if result.get("status") != "sent":
            raise RuntimeError("Instagram send could not be verified.")
    else:
        agent = _whatsapp(backend)
        if not agent.is_ready() and not agent.init(True):
            raise RuntimeError("WhatsApp Web requires login on the PC.")
        if not contacts.send_once(platform, agent, exact, message,
                                  still_authorized=lambda: authorized_until(platform) > time.time()):
            raise RuntimeError("WhatsApp send could not be verified.")
    return f"{platform.title()} send confirmed for {exact}."
