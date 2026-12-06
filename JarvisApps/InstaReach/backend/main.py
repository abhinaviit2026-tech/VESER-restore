"""
InstaReach – FastAPI Backend
All REST endpoints for the Instagram DM Automation Tool
"""
import random
import string
from datetime import datetime
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from database import get_conn, init_db
import ig_worker

# ── App setup ─────────────────────────────────────────
app = FastAPI(title="InstaReach API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve frontend
import os, pathlib
FRONTEND_DIR = pathlib.Path(__file__).parent.parent / "frontend"

app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.on_event("startup")
def startup():
    init_db()
    print("[OK] InstaReach API started!")


# ── Serve frontend ─────────────────────────────────────
@app.get("/", response_class=HTMLResponse)
def serve_frontend():
    index = FRONTEND_DIR / "index.html"
    return HTMLResponse(content=index.read_text(encoding="utf-8"))


# ══════════════════════════════════════════════════════
# ACCOUNTS
# ══════════════════════════════════════════════════════
class AccountIn(BaseModel):
    username: str
    password: str
    two_fa: Optional[str] = None
    proxy: Optional[str] = None


@app.get("/api/accounts")
def list_accounts():
    conn = get_conn()
    rows = conn.execute(
        "SELECT id, username, status, followers, dms_sent, proxy, created_at FROM accounts ORDER BY id DESC"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


@app.post("/api/accounts")
def add_account(data: AccountIn):
    conn = get_conn()
    try:
        conn.execute(
            "INSERT INTO accounts(username, password, two_fa, proxy) VALUES(?,?,?,?)",
            (data.username.lstrip("@"), data.password, data.two_fa, data.proxy)
        )
        conn.commit()
        acc_id = conn.execute("SELECT last_insert_rowid() as id").fetchone()["id"]
        conn.close()
        return {"ok": True, "id": acc_id, "message": "Account added. Click 'Login' to connect."}
    except Exception as e:
        conn.close()
        raise HTTPException(400, str(e))


@app.post("/api/accounts/{account_id}/login")
def login_account(account_id: int):
    result = ig_worker.login_account(account_id)
    if not result["ok"]:
        raise HTTPException(400, result["error"])
    return result


@app.post("/api/accounts/{account_id}/logout")
def logout_account(account_id: int):
    ig_worker.logout_account(account_id)
    return {"ok": True}


@app.delete("/api/accounts/{account_id}")
def delete_account(account_id: int):
    ig_worker.logout_account(account_id)
    conn = get_conn()
    conn.execute("DELETE FROM accounts WHERE id=?", (account_id,))
    conn.commit()
    conn.close()
    return {"ok": True}


# ══════════════════════════════════════════════════════
# TEMPLATES
# ══════════════════════════════════════════════════════
class TemplateIn(BaseModel):
    name: str
    body: str


@app.get("/api/templates")
def list_templates():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM templates ORDER BY id DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


@app.post("/api/templates")
def create_template(data: TemplateIn):
    conn = get_conn()
    conn.execute("INSERT INTO templates(name, body) VALUES(?,?)", (data.name, data.body))
    conn.commit()
    tid = conn.execute("SELECT last_insert_rowid() as id").fetchone()["id"]
    conn.close()
    return {"ok": True, "id": tid}


@app.put("/api/templates/{tid}")
def update_template(tid: int, data: TemplateIn):
    conn = get_conn()
    conn.execute("UPDATE templates SET name=?, body=? WHERE id=?", (data.name, data.body, tid))
    conn.commit()
    conn.close()
    return {"ok": True}


@app.delete("/api/templates/{tid}")
def delete_template(tid: int):
    conn = get_conn()
    conn.execute("DELETE FROM templates WHERE id=?", (tid,))
    conn.commit()
    conn.close()
    return {"ok": True}


# ══════════════════════════════════════════════════════
# LINKS
# ══════════════════════════════════════════════════════
class LinkIn(BaseModel):
    label: str
    original: str
    utm_source: Optional[str] = None
    utm_medium: Optional[str] = None
    utm_campaign: Optional[str] = None
    utm_content: Optional[str] = None


def _gen_code(n=6):
    return "".join(random.choices(string.ascii_letters + string.digits, k=n))


@app.get("/api/links")
def list_links():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM links ORDER BY id DESC").fetchall()
    conn.close()
    result = []
    for r in rows:
        d = dict(r)
        d["short_url"] = f"http://localhost:8000/r/{d['short_code']}"
        result.append(d)
    return result


@app.post("/api/links")
def create_link(data: LinkIn):
    code = _gen_code()
    conn = get_conn()
    # Build UTM URL
    url = data.original
    params = []
    if data.utm_source:  params.append(f"utm_source={data.utm_source}")
    if data.utm_medium:  params.append(f"utm_medium={data.utm_medium}")
    if data.utm_campaign: params.append(f"utm_campaign={data.utm_campaign}")
    if data.utm_content: params.append(f"utm_content={data.utm_content}")
    if params:
        sep = "&" if "?" in url else "?"
        url = url + sep + "&".join(params)

    conn.execute(
        "INSERT INTO links(label, original, short_code, utm_source, utm_medium, utm_campaign, utm_content) VALUES(?,?,?,?,?,?,?)",
        (data.label, url, code, data.utm_source, data.utm_medium, data.utm_campaign, data.utm_content)
    )
    conn.commit()
    lid = conn.execute("SELECT last_insert_rowid() as id").fetchone()["id"]
    conn.close()
    return {"ok": True, "id": lid, "short_code": code, "short_url": f"http://localhost:8000/r/{code}"}


@app.get("/r/{code}")
def redirect_link(code: str, request: Request):
    conn = get_conn()
    link = conn.execute("SELECT * FROM links WHERE short_code=?", (code,)).fetchone()
    if not link:
        conn.close()
        raise HTTPException(404, "Link not found")
    conn.execute("UPDATE links SET clicks=clicks+1 WHERE id=?", (link["id"],))
    conn.execute(
        "INSERT INTO click_logs(link_id, short_code, ip, user_agent) VALUES(?,?,?,?)",
        (link["id"], code, request.client.host, request.headers.get("user-agent", ""))
    )
    conn.commit()
    conn.close()
    return RedirectResponse(url=link["original"])


@app.delete("/api/links/{lid}")
def delete_link(lid: int):
    conn = get_conn()
    conn.execute("DELETE FROM links WHERE id=?", (lid,))
    conn.commit()
    conn.close()
    return {"ok": True}


# ══════════════════════════════════════════════════════
# TARGET LISTS
# ══════════════════════════════════════════════════════
class ListIn(BaseModel):
    name: str
    description: Optional[str] = ""


class BulkImportIn(BaseModel):
    list_id: int
    usernames: list[str]


@app.get("/api/lists")
def get_lists():
    conn = get_conn()
    rows = conn.execute(
        "SELECT tl.*, COUNT(t.id) as count FROM target_lists tl LEFT JOIN targets t ON t.list_id=tl.id GROUP BY tl.id ORDER BY tl.id DESC"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


@app.post("/api/lists")
def create_list(data: ListIn):
    conn = get_conn()
    conn.execute("INSERT INTO target_lists(name, description) VALUES(?,?)", (data.name, data.description))
    conn.commit()
    lid = conn.execute("SELECT last_insert_rowid() as id").fetchone()["id"]
    conn.close()
    return {"ok": True, "id": lid}


@app.delete("/api/lists/{lid}")
def delete_list(lid: int):
    conn = get_conn()
    conn.execute("DELETE FROM target_lists WHERE id=?", (lid,))
    conn.commit()
    conn.close()
    return {"ok": True}


@app.post("/api/lists/import")
def bulk_import(data: BulkImportIn):
    conn = get_conn()
    imported = 0
    skipped = 0
    for u in data.usernames:
        u = u.strip().lstrip("@")
        if not u:
            continue
        try:
            conn.execute("INSERT INTO targets(list_id, username) VALUES(?,?)", (data.list_id, u))
            imported += 1
        except Exception:
            skipped += 1
    conn.commit()
    conn.close()
    return {"ok": True, "imported": imported, "skipped": skipped}


@app.get("/api/lists/{lid}/targets")
def get_targets(lid: int, page: int = 1, per_page: int = 50):
    offset = (page - 1) * per_page
    conn = get_conn()
    total = conn.execute("SELECT COUNT(*) as n FROM targets WHERE list_id=?", (lid,)).fetchone()["n"]
    rows = conn.execute(
        "SELECT * FROM targets WHERE list_id=? LIMIT ? OFFSET ?", (lid, per_page, offset)
    ).fetchall()
    conn.close()
    return {"total": total, "page": page, "items": [dict(r) for r in rows]}


# ══════════════════════════════════════════════════════
# CAMPAIGNS
# ══════════════════════════════════════════════════════
class CampaignIn(BaseModel):
    name: str
    account_id: int
    list_id: int
    template_id: int
    link_id: Optional[int] = None
    rate_per_hour: int = 20
    scheduled_at: Optional[str] = None


@app.get("/api/campaigns")
def list_campaigns():
    conn = get_conn()
    rows = conn.execute("""
        SELECT c.*,
               a.username as account_name,
               tl.name as list_name,
               tp.name as template_name,
               l.label as link_label
        FROM campaigns c
        LEFT JOIN accounts a ON a.id = c.account_id
        LEFT JOIN target_lists tl ON tl.id = c.list_id
        LEFT JOIN templates tp ON tp.id = c.template_id
        LEFT JOIN links l ON l.id = c.link_id
        ORDER BY c.id DESC
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


@app.post("/api/campaigns")
def create_campaign(data: CampaignIn):
    # Get total targets in list
    conn = get_conn()
    total = conn.execute("SELECT COUNT(*) as n FROM targets WHERE list_id=?", (data.list_id,)).fetchone()["n"]
    conn.execute(
        """INSERT INTO campaigns
           (name, account_id, list_id, template_id, link_id, rate_per_hour, total, scheduled_at, status)
           VALUES(?,?,?,?,?,?,?,?,?)""",
        (data.name, data.account_id, data.list_id, data.template_id,
         data.link_id, data.rate_per_hour, total,
         data.scheduled_at, "scheduled" if data.scheduled_at else "draft")
    )
    conn.commit()
    cid = conn.execute("SELECT last_insert_rowid() as id").fetchone()["id"]
    conn.close()
    return {"ok": True, "id": cid}


@app.post("/api/campaigns/{cid}/start")
def start_campaign(cid: int):
    result = ig_worker.start_campaign(cid)
    if not result["ok"]:
        raise HTTPException(400, result["error"])
    return result


@app.post("/api/campaigns/{cid}/stop")
def stop_campaign(cid: int):
    return ig_worker.stop_campaign(cid)


@app.get("/api/campaigns/{cid}/progress")
def campaign_progress(cid: int):
    return ig_worker.get_campaign_progress(cid)


@app.delete("/api/campaigns/{cid}")
def delete_campaign(cid: int):
    ig_worker.stop_campaign(cid)
    conn = get_conn()
    conn.execute("DELETE FROM campaigns WHERE id=?", (cid,))
    conn.commit()
    conn.close()
    return {"ok": True}


# ══════════════════════════════════════════════════════
# QUICK DM
# ══════════════════════════════════════════════════════
class QuickDMIn(BaseModel):
    account_id: int
    username: str
    message: str


@app.post("/api/quick-dm")
def quick_dm(data: QuickDMIn):
    result = ig_worker.send_single_dm(data.account_id, data.username, data.message)
    if not result["ok"]:
        raise HTTPException(400, result["error"])
    return result


# ══════════════════════════════════════════════════════
# ANALYTICS
# ══════════════════════════════════════════════════════
@app.get("/api/analytics")
def analytics():
    conn = get_conn()
    total_sent = conn.execute("SELECT COALESCE(SUM(sent),0) as n FROM campaigns").fetchone()["n"]
    total_clicks = conn.execute("SELECT COALESCE(SUM(clicks),0) as n FROM links").fetchone()["n"]
    total_accounts = conn.execute("SELECT COUNT(*) as n FROM accounts WHERE status='active'").fetchone()["n"]
    active_campaigns = conn.execute("SELECT COUNT(*) as n FROM campaigns WHERE status='active'").fetchone()["n"]

    # Last 7 days DM log
    daily = conn.execute("""
        SELECT strftime('%Y-%m-%d', sent_at) as day, COUNT(*) as count
        FROM dm_logs
        WHERE status='sent' AND sent_at >= datetime('now', '-7 days')
        GROUP BY day ORDER BY day ASC
    """).fetchall()

    # Campaign breakdown
    camps = conn.execute("""
        SELECT name, sent, total, clicks FROM campaigns ORDER BY sent DESC LIMIT 5
    """).fetchall()

    conn.close()
    return {
        "total_sent": total_sent,
        "total_clicks": total_clicks,
        "active_accounts": total_accounts,
        "active_campaigns": active_campaigns,
        "daily_chart": [dict(r) for r in daily],
        "campaigns": [dict(r) for r in camps],
    }


# ══════════════════════════════════════════════════════
# DM LOGS
# ══════════════════════════════════════════════════════
@app.get("/api/logs")
def get_logs(campaign_id: Optional[int] = None, limit: int = 100):
    conn = get_conn()
    if campaign_id:
        rows = conn.execute(
            "SELECT * FROM dm_logs WHERE campaign_id=? ORDER BY id DESC LIMIT ?",
            (campaign_id, limit)
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM dm_logs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
