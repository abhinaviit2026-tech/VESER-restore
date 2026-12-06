"""
InstaReach – Instagram DM Worker
Real DM sending using instagrapi with rate limiting and queue
"""
import threading
import time
import random
import json
import re
from datetime import datetime
from pathlib import Path
from database import get_conn

try:
    from instagrapi import Client
    from instagrapi.exceptions import (
        LoginRequired, ChallengeRequired, TwoFactorRequired,
        ClientError, UserNotFound, DirectThreadNotFound
    )
    INSTAGRAPI_AVAILABLE = True
except ImportError:
    INSTAGRAPI_AVAILABLE = False
    print("⚠️  instagrapi not available – running in DEMO mode")


# ── In-memory session store ────────────────────────────
_ig_clients: dict[int, "Client"] = {}
_client_lock = threading.Lock()

# ── Active campaign workers ────────────────────────────
_workers: dict[int, threading.Thread] = {}
_stop_flags: dict[int, threading.Event] = {}


def _get_client(account_id: int):
    with _client_lock:
        return _ig_clients.get(account_id)


def _set_client(account_id: int, cl):
    with _client_lock:
        _ig_clients[account_id] = cl


# ── Account login ──────────────────────────────────────
def login_account(account_id: int) -> dict:
    if not INSTAGRAPI_AVAILABLE:
        _update_account_status(account_id, "demo")
        return {"ok": True, "mode": "demo"}

    conn = get_conn()
    row = conn.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
    conn.close()
    if not row:
        return {"ok": False, "error": "Account not found"}

    cl = Client()
    cl.delay_range = [1, 3]

    # Proxy
    if row["proxy"]:
        cl.set_proxy(row["proxy"])

    # Restore session if available
    if row["session_data"]:
        try:
            session = json.loads(row["session_data"])
            cl.set_settings(session)
            cl.login(row["username"], row["password"])
            _set_client(account_id, cl)
            _update_account_status(account_id, "active")
            return {"ok": True, "mode": "session_restored"}
        except Exception:
            pass  # Fall through to fresh login

    try:
        cl.login(row["username"], row["password"])
    except TwoFactorRequired:
        if row["two_fa"]:
            try:
                import pyotp
                totp = pyotp.TOTP(row["two_fa"])
                cl.login(row["username"], row["password"], verification_code=totp.now())
            except Exception as e:
                return {"ok": False, "error": f"2FA failed: {e}"}
        else:
            return {"ok": False, "error": "2FA required but no secret provided"}
    except ChallengeRequired:
        return {"ok": False, "error": "Instagram challenge required. Solve it manually first."}
    except Exception as e:
        _update_account_status(account_id, "error")
        return {"ok": False, "error": str(e)}

    # Save session
    session_data = json.dumps(cl.get_settings())
    conn = get_conn()
    conn.execute(
        "UPDATE accounts SET session_data=?, status='active', followers=? WHERE id=?",
        (session_data, cl.user_info_by_username_v1(row["username"]).follower_count, account_id)
    )
    conn.commit()
    conn.close()

    _set_client(account_id, cl)
    _update_account_status(account_id, "active")
    return {"ok": True, "mode": "fresh_login"}


def _update_account_status(account_id: int, status: str):
    conn = get_conn()
    conn.execute("UPDATE accounts SET status=? WHERE id=?", (status, account_id))
    conn.commit()
    conn.close()


def logout_account(account_id: int):
    cl = _get_client(account_id)
    if cl:
        try:
            cl.logout()
        except Exception:
            pass
        with _client_lock:
            _ig_clients.pop(account_id, None)
    _update_account_status(account_id, "disconnected")


# ── Message rendering ──────────────────────────────────
def render_message(template: str, username: str, link: str, extra: dict = None) -> str:
    msg = template.replace("{{username}}", username)
    msg = msg.replace("{{first_name}}", username.split("_")[0].capitalize())
    msg = msg.replace("{{link}}", link)
    msg = msg.replace("{{date}}", datetime.now().strftime("%B %d"))
    if extra:
        for k, v in extra.items():
            msg = msg.replace(f"{{{{{k}}}}}", str(v))
    return msg


# ── Campaign worker ────────────────────────────────────
def start_campaign(campaign_id: int):
    if campaign_id in _workers and _workers[campaign_id].is_alive():
        return {"ok": False, "error": "Campaign already running"}

    stop_flag = threading.Event()
    _stop_flags[campaign_id] = stop_flag

    t = threading.Thread(target=_campaign_worker, args=(campaign_id, stop_flag), daemon=True)
    _workers[campaign_id] = t
    t.start()

    conn = get_conn()
    conn.execute(
        "UPDATE campaigns SET status='active', started_at=datetime('now') WHERE id=?",
        (campaign_id,)
    )
    conn.commit()
    conn.close()
    return {"ok": True}


def stop_campaign(campaign_id: int):
    flag = _stop_flags.get(campaign_id)
    if flag:
        flag.set()
    conn = get_conn()
    conn.execute("UPDATE campaigns SET status='paused' WHERE id=?", (campaign_id,))
    conn.commit()
    conn.close()
    return {"ok": True}


def _campaign_worker(campaign_id: int, stop_flag: threading.Event):
    conn = get_conn()
    camp = conn.execute("SELECT * FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
    if not camp:
        conn.close()
        return

    template_row = conn.execute("SELECT body FROM templates WHERE id=?", (camp["template_id"],)).fetchone()
    template_body = template_row["body"] if template_row else "Hey {{username}}! Check this: {{link}}"

    link_row = conn.execute("SELECT * FROM links WHERE id=?", (camp["link_id"],)).fetchone() if camp["link_id"] else None
    link_url = (link_row["short_code"] and f"https://igr.lk/{link_row['short_code']}") if link_row else ""

    # Get un-messaged targets from list
    targets = conn.execute(
        "SELECT username FROM targets WHERE list_id=? AND messaged=0",
        (camp["list_id"],)
    ).fetchall()
    conn.close()

    rate = max(1, camp["rate_per_hour"])
    delay_base = 3600 / rate  # seconds per DM

    client = _get_client(camp["account_id"])
    use_demo = (client is None) or (not INSTAGRAPI_AVAILABLE)

    for row in targets:
        if stop_flag.is_set():
            break

        username = row["username"]
        message = render_message(template_body, username, link_url)

        # Random human-like delay ±30%
        jitter = delay_base * random.uniform(0.7, 1.3)
        time.sleep(max(2, jitter))

        success = False
        error_msg = None

        if use_demo:
            # DEMO mode: simulate sending
            time.sleep(random.uniform(0.3, 0.8))
            success = random.random() > 0.05  # 95% success rate in demo
            error_msg = None if success else "Simulated error"
        else:
            try:
                user_id = client.user_id_from_username(username)
                client.direct_send(message, [user_id])
                success = True
            except UserNotFound:
                error_msg = "User not found"
            except LoginRequired:
                error_msg = "Login required"
                stop_flag.set()
            except ClientError as e:
                error_msg = str(e)
                if "feedback_required" in str(e).lower():
                    stop_flag.set()  # Account might be rate-limited
            except Exception as e:
                error_msg = str(e)

        # Log result
        conn2 = get_conn()
        conn2.execute(
            "INSERT INTO dm_logs(campaign_id, account_id, target_user, message, status, error) VALUES(?,?,?,?,?,?)",
            (campaign_id, camp["account_id"], username,
             message, "sent" if success else "failed", error_msg)
        )
        if success:
            conn2.execute("UPDATE targets SET messaged=1 WHERE list_id=? AND username=?",
                          (camp["list_id"], username))
            conn2.execute("UPDATE campaigns SET sent=sent+1 WHERE id=?", (campaign_id,))
            conn2.execute("UPDATE accounts SET dms_sent=dms_sent+1 WHERE id=?", (camp["account_id"],))
        conn2.commit()
        conn2.close()

    # Mark completed
    conn3 = get_conn()
    if not stop_flag.is_set():
        conn3.execute(
            "UPDATE campaigns SET status='completed', finished_at=datetime('now') WHERE id=?",
            (campaign_id,)
        )
    conn3.commit()
    conn3.close()


# ── Quick single DM ────────────────────────────────────
def send_single_dm(account_id: int, username: str, message: str) -> dict:
    if not INSTAGRAPI_AVAILABLE:
        return {"ok": True, "mode": "demo", "note": "Demo mode – not actually sent"}

    cl = _get_client(account_id)
    if not cl:
        return {"ok": False, "error": "Account not logged in"}
    try:
        uid = cl.user_id_from_username(username)
        cl.direct_send(message, [uid])
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def get_campaign_progress(campaign_id: int) -> dict:
    conn = get_conn()
    camp = conn.execute("SELECT sent, total, status FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
    recent = conn.execute(
        "SELECT target_user, status, error, sent_at FROM dm_logs WHERE campaign_id=? ORDER BY id DESC LIMIT 10",
        (campaign_id,)
    ).fetchall()
    conn.close()
    if not camp:
        return {}
    return {
        "sent": camp["sent"], "total": camp["total"], "status": camp["status"],
        "recent_logs": [dict(r) for r in recent]
    }
