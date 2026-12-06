"""
InstaAPI - instagram_api.py
Official Instagram Graph API wrapper
Docs: https://developers.facebook.com/docs/instagram-api
"""
import httpx
import hashlib
import hmac
import json
from database import get_conn, get_config

GRAPH = "https://graph.facebook.com/v21.0"


# ══════════════════════════════════════════════
# SEND DM via Instagram Messaging API
# ══════════════════════════════════════════════
def send_dm(recipient_ig_id: str, message: str, access_token: str, ig_user_id: str) -> dict:
    """
    Send a DM to a user via official Instagram Messaging API.
    Docs: https://developers.facebook.com/docs/messenger-platform/instagram/features/send-message
    
    Requirements:
    - instagram_manage_messages permission
    - Business/Creator IG account linked to Facebook Page
    - User must have commented / interacted with your content
    """
    url = f"{GRAPH}/{ig_user_id}/messages"
    payload = {
        "recipient": {"id": recipient_ig_id},
        "message": {"text": message},
        "messaging_type": "RESPONSE",
        "access_token": access_token,
    }
    try:
        r = httpx.post(url, json=payload, timeout=15)
        data = r.json()
        if r.status_code == 200 and "message_id" in data:
            return {"ok": True, "message_id": data["message_id"]}
        else:
            return {"ok": False, "error": data.get("error", {}).get("message", str(data))}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ══════════════════════════════════════════════
# VERIFY App Secret (webhook signature check)
# ══════════════════════════════════════════════
def verify_signature(payload_bytes: bytes, sig_header: str, app_secret: str) -> bool:
    """Instagram signs webhook POST body with HMAC-SHA256 using App Secret."""
    if not sig_header or not sig_header.startswith("sha256="):
        return False
    expected = hmac.new(
        app_secret.encode(), payload_bytes, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, sig_header[7:])


# ══════════════════════════════════════════════
# GET account info
# ══════════════════════════════════════════════
def get_me(access_token: str) -> dict:
    """Get Instagram Business account info."""
    r = httpx.get(f"{GRAPH}/me", params={
        "fields": "id,name,username,followers_count,media_count,profile_picture_url",
        "access_token": access_token
    }, timeout=10)
    return r.json()


# ══════════════════════════════════════════════
# GET recent media / posts
# ══════════════════════════════════════════════
def get_recent_posts(ig_user_id: str, access_token: str, limit: int = 10) -> dict:
    """Get recent posts from the account."""
    r = httpx.get(f"{GRAPH}/{ig_user_id}/media", params={
        "fields": "id,caption,media_type,permalink,timestamp,like_count,comments_count",
        "limit": limit,
        "access_token": access_token
    }, timeout=10)
    return r.json()


# ══════════════════════════════════════════════
# SUBSCRIBE to webhooks
# ══════════════════════════════════════════════
def subscribe_webhooks(app_id: str, access_token: str, callback_url: str, verify_token: str) -> dict:
    """Subscribe to Instagram comment webhooks."""
    r = httpx.post(f"{GRAPH}/{app_id}/subscriptions", data={
        "object": "instagram",
        "callback_url": callback_url,
        "fields": "comments,mentions",
        "verify_token": verify_token,
        "access_token": access_token,
    }, timeout=15)
    return r.json()


def subscribe_page(ig_user_id: str, access_token: str) -> dict:
    """Subscribe page to get comment events."""
    r = httpx.post(f"{GRAPH}/{ig_user_id}/subscribed_apps", params={
        "subscribed_fields": "comments,mentions",
        "access_token": access_token,
    }, timeout=10)
    return r.json()


# ══════════════════════════════════════════════
# GET commenter user ID from comment ID
# ══════════════════════════════════════════════
def get_comment_details(comment_id: str, access_token: str) -> dict:
    """Get commenter's IG user ID and username from comment."""
    r = httpx.get(f"{GRAPH}/{comment_id}", params={
        "fields": "id,text,username,from,timestamp",
        "access_token": access_token
    }, timeout=10)
    return r.json()


# ══════════════════════════════════════════════
# KEYWORD MATCHING
# ══════════════════════════════════════════════
def match_keyword(comment_text: str, keyword: str, match_type: str) -> bool:
    text = comment_text.lower().strip()
    kw = keyword.lower().strip()
    if match_type == "exact":
        return text == kw
    elif match_type == "startswith":
        return text.startswith(kw)
    else:  # contains (default)
        return kw in text


# ══════════════════════════════════════════════
# RENDER message template
# ══════════════════════════════════════════════
def render_message(template: str, username: str, extra: dict = None) -> str:
    msg = template
    msg = msg.replace("{{username}}", username)
    msg = msg.replace("{{first_name}}", username.split(".")[0].split("_")[0].capitalize())
    if extra:
        for k, v in extra.items():
            msg = msg.replace(f"{{{{{k}}}}}", str(v))
    return msg


# ══════════════════════════════════════════════
# PROCESS incoming webhook comment event
# ══════════════════════════════════════════════
def process_comment_event(entry: dict) -> list[dict]:
    """
    Parse Instagram webhook payload and return list of comment events.
    Webhook payload structure:
    {
      "object": "instagram",
      "entry": [{
        "id": "<ig_user_id>",
        "changes": [{
          "field": "comments",
          "value": {
            "id": "<comment_id>",
            "text": "<comment_text>",
            "media": {"id": "<post_id>"},
            "from": {"id": "<commenter_id>", "username": "<commenter_username>"}
          }
        }]
      }]
    }
    """
    events = []
    for change in entry.get("changes", []):
        if change.get("field") != "comments":
            continue
        val = change.get("value", {})
        events.append({
            "comment_id": val.get("id", ""),
            "post_id":    val.get("media", {}).get("id", ""),
            "text":       val.get("text", ""),
            "from_id":    val.get("from", {}).get("id", ""),
            "from_name":  val.get("from", {}).get("username", "unknown"),
        })
    return events
