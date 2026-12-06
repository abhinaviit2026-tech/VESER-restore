"""
InstaAPI - main.py
FastAPI backend: webhook receiver + REST API
"""
import json
import os
from typing import Optional
from fastapi import FastAPI, Request, HTTPException, BackgroundTasks, Query
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import pathlib

from database import get_conn, init_db, get_config, set_config

# ── Notification file (tray.py reads this for Windows popups) ──
NOTIF_FILE = pathlib.Path(__file__).parent / "data" / "notifications.jsonl"

def _write_notif(to: str, keyword: str, msg: str):
    """Append notification event so tray app can show Windows balloon."""
    try:
        NOTIF_FILE.parent.mkdir(parents=True, exist_ok=True)
        entry = json.dumps({"to": to, "keyword": keyword, "msg": msg[:120]},
                           ensure_ascii=False)
        with open(NOTIF_FILE, "a", encoding="utf-8") as f:
            f.write(entry + "\n")
    except Exception:
        pass
from instagram_api import (
    send_dm, verify_signature, get_me, get_recent_posts,
    subscribe_webhooks, subscribe_page,
    match_keyword, render_message, process_comment_event
)

# ── App ────────────────────────────────────────
app = FastAPI(title="InstaAPI – Comment-to-DM Automation", version="2.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

FRONTEND = pathlib.Path(__file__).parent.parent / "frontend"
app.mount("/static", StaticFiles(directory=str(FRONTEND)), name="static")


@app.on_event("startup")
def startup():
    init_db()
    print("[OK] InstaAPI server started on http://localhost:8000")


# ── Serve UI ───────────────────────────────────
@app.get("/", response_class=HTMLResponse)
def index():
    return HTMLResponse((FRONTEND / "index.html").read_text(encoding="utf-8"))


# ══════════════════════════════════════════════
#  WEBHOOK (Instagram sends events here)
# ══════════════════════════════════════════════

@app.get("/webhook")
def webhook_verify(
    hub_mode: str = Query(None, alias="hub.mode"),
    hub_verify_token: str = Query(None, alias="hub.verify_token"),
    hub_challenge: str = Query(None, alias="hub.challenge"),
):
    """
    Instagram webhook verification handshake.
    Instagram GETs this URL with hub.challenge when you subscribe.
    Must return hub.challenge as plain text.
    """
    cfg = get_config()
    if hub_mode == "subscribe" and hub_verify_token == cfg.get("verify_token", "instaapi_secret"):
        print("[Webhook] Verification successful!")
        return PlainTextResponse(hub_challenge)
    raise HTTPException(403, "Verification token mismatch")


@app.post("/webhook")
async def webhook_receive(request: Request, background_tasks: BackgroundTasks):
    """
    Receive Instagram comment events.
    Instagram POSTs here when someone comments on your post.
    """
    body_bytes = await request.body()

    # Signature verification (security)
    cfg = get_config()
    app_secret = cfg.get("app_secret", "")
    sig = request.headers.get("x-hub-signature-256", "")
    if app_secret and sig:
        if not verify_signature(body_bytes, sig, app_secret):
            raise HTTPException(403, "Invalid signature")

    try:
        payload = json.loads(body_bytes)
    except Exception:
        return {"ok": False}

    if payload.get("object") != "instagram":
        return {"ok": True, "skipped": "not instagram"}

    # Process in background so we return 200 fast
    background_tasks.add_task(handle_comment_events, payload, cfg)
    return {"ok": True}


def handle_comment_events(payload: dict, cfg: dict):
    """Background task: check keywords, send DMs."""
    access_token = cfg.get("access_token", "")
    ig_user_id = cfg.get("ig_user_id", "")
    if not access_token or not ig_user_id:
        print("[Webhook] No access_token/ig_user_id configured, skipping")
        return

    # Load active triggers
    conn = get_conn()
    triggers = conn.execute(
        "SELECT * FROM triggers WHERE active=1"
    ).fetchall()
    conn.close()

    if not triggers:
        return

    for entry in payload.get("entry", []):
        events = process_comment_event(entry)
        for ev in events:
            _process_single_comment(ev, triggers, access_token, ig_user_id)


def _process_single_comment(ev: dict, triggers, access_token: str, ig_user_id: str):
    comment_id   = ev["comment_id"]
    post_id      = ev["post_id"]
    comment_text = ev["text"]
    from_id      = ev["from_id"]
    from_name    = ev["from_name"]

    # Save comment to DB
    conn = get_conn()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO comments(comment_id,post_id,commenter_ig_id,commenter_name,comment_text) VALUES(?,?,?,?,?)",
            (comment_id, post_id, from_id, from_name, comment_text)
        )
        conn.commit()
    except Exception:
        pass

    # Skip own account comments
    if from_id == ig_user_id:
        conn.close()
        return

    # Check each trigger
    matched = False
    for trig in triggers:
        # Post filter (optional: only watch a specific post)
        if trig["post_filter"] and trig["post_filter"] != post_id:
            continue

        if match_keyword(comment_text, trig["keyword"], trig["match_type"]):
            # Render personalised message
            message = render_message(trig["dm_message"], from_name)

            print(f"[Trigger] @{from_name} commented '{comment_text}' -> sending DM")
            result = send_dm(from_id, message, access_token, ig_user_id)

            # Fire Windows notification via tray app
            if result["ok"]:
                _write_notif(to=from_name, keyword=trig["keyword"], msg=message)

            # Log it
            conn.execute(
                """INSERT INTO dm_logs
                   (trigger_id,comment_id,recipient_ig_id,recipient_name,message_sent,status,error,ig_message_id)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (trig["id"], comment_id, from_id, from_name, message,
                 "sent" if result["ok"] else "failed",
                 result.get("error"),
                 result.get("message_id"))
            )
            conn.execute(
                "UPDATE comments SET triggered=1 WHERE comment_id=?", (comment_id,)
            )
            conn.commit()
            matched = True
            break  # first matching trigger wins per comment

    conn.close()


# ══════════════════════════════════════════════
#  CONFIG API
# ══════════════════════════════════════════════

class ConfigIn(BaseModel):
    app_id: str
    app_secret: str
    access_token: str
    ig_user_id: str
    verify_token: str = "instaapi_secret"


@app.get("/api/config")
def api_get_config():
    cfg = get_config()
    # Mask secrets for display
    return {
        "app_id": cfg.get("app_id", ""),
        "app_secret": "••••••" if cfg.get("app_secret") else "",
        "access_token": cfg.get("access_token", "")[:20] + "…" if cfg.get("access_token") else "",
        "ig_user_id": cfg.get("ig_user_id", ""),
        "verify_token": cfg.get("verify_token", "instaapi_secret"),
        "configured": bool(cfg.get("access_token") and cfg.get("ig_user_id")),
    }


@app.post("/api/config")
def api_save_config(data: ConfigIn):
    set_config({
        "app_id": data.app_id,
        "app_secret": data.app_secret,
        "access_token": data.access_token,
        "ig_user_id": data.ig_user_id,
        "verify_token": data.verify_token,
    })
    return {"ok": True}


@app.get("/api/me")
def api_me():
    cfg = get_config()
    token = cfg.get("access_token")
    if not token:
        raise HTTPException(400, "Access token not configured")
    return get_me(token)


@app.get("/api/posts")
def api_posts():
    cfg = get_config()
    if not cfg.get("access_token") or not cfg.get("ig_user_id"):
        raise HTTPException(400, "Not configured")
    return get_recent_posts(cfg["ig_user_id"], cfg["access_token"])


@app.post("/api/subscribe-webhook")
def api_subscribe(callback_url: str = Query(...)):
    """Subscribe to Instagram webhooks with given public URL."""
    cfg = get_config()
    if not cfg.get("app_id") or not cfg.get("access_token"):
        raise HTTPException(400, "Configure app_id and access_token first")
    r1 = subscribe_webhooks(
        cfg["app_id"], cfg["access_token"],
        callback_url + "/webhook", cfg.get("verify_token", "instaapi_secret")
    )
    r2 = subscribe_page(cfg["ig_user_id"], cfg["access_token"])
    return {"app_subscription": r1, "page_subscription": r2}


@app.post("/api/test-dm")
def api_test_dm(recipient_id: str = Query(...), message: str = Query(...)):
    """Test DM sending directly."""
    cfg = get_config()
    if not cfg.get("access_token") or not cfg.get("ig_user_id"):
        raise HTTPException(400, "Not configured")
    return send_dm(recipient_id, message, cfg["access_token"], cfg["ig_user_id"])


# ══════════════════════════════════════════════
#  TRIGGERS API
# ══════════════════════════════════════════════

class TriggerIn(BaseModel):
    keyword: str
    match_type: str = "contains"   # contains | exact | startswith
    dm_message: str
    post_filter: Optional[str] = ""
    active: int = 1


@app.get("/api/triggers")
def list_triggers():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM triggers ORDER BY id DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


@app.post("/api/triggers")
def create_trigger(data: TriggerIn):
    conn = get_conn()
    conn.execute(
        "INSERT INTO triggers(keyword,match_type,dm_message,post_filter,active) VALUES(?,?,?,?,?)",
        (data.keyword, data.match_type, data.dm_message, data.post_filter or "", data.active)
    )
    conn.commit()
    tid = conn.execute("SELECT last_insert_rowid() as id").fetchone()["id"]
    conn.close()
    return {"ok": True, "id": tid}


@app.put("/api/triggers/{tid}")
def update_trigger(tid: int, data: TriggerIn):
    conn = get_conn()
    conn.execute(
        "UPDATE triggers SET keyword=?,match_type=?,dm_message=?,post_filter=?,active=? WHERE id=?",
        (data.keyword, data.match_type, data.dm_message, data.post_filter or "", data.active, tid)
    )
    conn.commit()
    conn.close()
    return {"ok": True}


@app.patch("/api/triggers/{tid}/toggle")
def toggle_trigger(tid: int):
    conn = get_conn()
    conn.execute("UPDATE triggers SET active = CASE WHEN active=1 THEN 0 ELSE 1 END WHERE id=?", (tid,))
    conn.commit()
    row = conn.execute("SELECT active FROM triggers WHERE id=?", (tid,)).fetchone()
    conn.close()
    return {"ok": True, "active": row["active"]}


@app.delete("/api/triggers/{tid}")
def delete_trigger(tid: int):
    conn = get_conn()
    conn.execute("DELETE FROM triggers WHERE id=?", (tid,))
    conn.commit()
    conn.close()
    return {"ok": True}


# ══════════════════════════════════════════════
#  COMMENTS + LOGS
# ══════════════════════════════════════════════

@app.get("/api/comments")
def get_comments(limit: int = 100):
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM comments ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


@app.get("/api/logs")
def get_logs(limit: int = 200):
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM dm_logs ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ══════════════════════════════════════════════
#  STATS / DASHBOARD
# ══════════════════════════════════════════════

@app.get("/api/stats")
def get_stats():
    conn = get_conn()
    total_comments = conn.execute("SELECT COUNT(*) as n FROM comments").fetchone()["n"]
    total_triggered = conn.execute("SELECT COUNT(*) as n FROM comments WHERE triggered=1").fetchone()["n"]
    total_sent = conn.execute("SELECT COUNT(*) as n FROM dm_logs WHERE status='sent'").fetchone()["n"]
    total_failed = conn.execute("SELECT COUNT(*) as n FROM dm_logs WHERE status='failed'").fetchone()["n"]
    active_triggers = conn.execute("SELECT COUNT(*) as n FROM triggers WHERE active=1").fetchone()["n"]

    # Recent 24h DMs
    sent_24h = conn.execute(
        "SELECT COUNT(*) as n FROM dm_logs WHERE status='sent' AND sent_at >= datetime('now','-1 day')"
    ).fetchone()["n"]

    # Hourly chart (last 12 hours)
    hourly = conn.execute("""
        SELECT strftime('%H', sent_at) as hr, COUNT(*) as count
        FROM dm_logs WHERE status='sent'
        AND sent_at >= datetime('now','-12 hours')
        GROUP BY hr ORDER BY hr
    """).fetchall()

    # Top keywords by DM count
    top_kw = conn.execute("""
        SELECT t.keyword, COUNT(d.id) as count
        FROM dm_logs d JOIN triggers t ON t.id=d.trigger_id
        GROUP BY t.keyword ORDER BY count DESC LIMIT 5
    """).fetchall()

    conn.close()
    return {
        "total_comments": total_comments,
        "total_triggered": total_triggered,
        "total_sent": total_sent,
        "total_failed": total_failed,
        "active_triggers": active_triggers,
        "sent_24h": sent_24h,
        "hourly_chart": [dict(r) for r in hourly],
        "top_keywords": [dict(r) for r in top_kw],
    }


# ══════════════════════════════════════════════
#  SIMULATE COMMENT (for testing without real webhook)
# ══════════════════════════════════════════════

class SimulateIn(BaseModel):
    from_id: str = "test_user_123"
    from_name: str = "test_user"
    comment_text: str
    post_id: str = "test_post_1"


@app.post("/api/simulate")
def simulate_comment(data: SimulateIn, background_tasks: BackgroundTasks):
    """
    Simulate a comment event for testing.
    This is what Instagram webhook would send in real life.
    """
    cfg = get_config()
    if not cfg.get("ig_user_id"):
        raise HTTPException(400, "Configure ig_user_id first")

    conn = get_conn()
    triggers = conn.execute("SELECT * FROM triggers WHERE active=1").fetchall()
    conn.close()

    fake_event = {
        "comment_id": f"sim_{data.from_id}_{data.comment_text[:10]}",
        "post_id": data.post_id,
        "text": data.comment_text,
        "from_id": data.from_id,
        "from_name": data.from_name,
    }
    background_tasks.add_task(
        _process_single_comment, fake_event, triggers,
        cfg.get("access_token", ""), cfg.get("ig_user_id", "")
    )
    return {"ok": True, "message": "Simulated comment processed"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
