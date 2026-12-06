from __future__ import annotations

import time
from urllib.error import HTTPError
from io import BytesIO
from urllib.parse import parse_qs, urlparse

import pytest

from vesper_os.communications.system import CommunicationConfig, CommunicationSystem, EventType, MetaOAuthExchangeError
from vesper_os.config import SecretStore


def _system(tmp_path, sent):
    config = CommunicationConfig(short_delay=0.01, long_delay=0.02, long_threshold=5, max_agents=2)
    return CommunicationSystem(tmp_path, config=config,
                               send_impl=lambda platform, recipient, message: sent.append((platform, recipient, message)) or {"id": "sent"})


def test_autonomous_task_requires_explicit_authorization(tmp_path):
    system = _system(tmp_path, [])
    with pytest.raises(PermissionError):
        system.create_task("whatsapp", "15551234567", "collect requirements", "autonomous")


def test_task_persists_and_can_be_cancelled(tmp_path):
    system = _system(tmp_path, [])
    task = system.create_task("gmail", "client@example.com", "summarize thread", "hybrid")
    assert system.store.task(task["id"])["status"] in {"queued", "waiting"}
    assert system.set_status(task["id"], "cancelled")["status"] == "cancelled"
    assert any(e["type"] == EventType.TASK_CANCELLED for e in system.store.events())


def test_short_and_long_messages_are_scheduled_without_blocking(tmp_path, monkeypatch):
    sent = []; system = _system(tmp_path, sent)
    monkeypatch.setattr(system, "configured", lambda platform: (True, "configured"))
    start = time.monotonic()
    short = system.schedule_send("whatsapp", "1", "hello", confirmed=True)
    long = system.schedule_send("instagram", "2", "long-message", confirmed=True)
    assert time.monotonic() - start < 0.05
    assert short["delay_seconds"] == 0.01 and long["delay_seconds"] == 0.02
    time.sleep(0.08)
    assert set(sent) == {("whatsapp", "1", "hello"), ("instagram", "2", "long-message")}


def test_messages_are_ordered_within_one_conversation(tmp_path, monkeypatch):
    sent = []; system = _system(tmp_path, sent)
    monkeypatch.setattr(system, "configured", lambda platform: (True, "configured"))
    system.schedule_send("whatsapp", "same", "one", confirmed=True)
    system.schedule_send("whatsapp", "same", "two", confirmed=True)
    time.sleep(0.08)
    assert [message for _, _, message in sent] == ["one", "two"]


def test_confirmation_and_webhook_deduplication(tmp_path):
    system = _system(tmp_path, [])
    pending = system.schedule_send("whatsapp", "1", "hello", confirmed=False)
    assert pending["state"] == "approval_required"
    assert system.receive_webhook("whatsapp", "evt-1", "1", "hi") is True
    assert system.receive_webhook("whatsapp", "evt-1", "1", "hi") is False


def test_meta_signature_verification():
    import hashlib, hmac
    raw, secret = b'{"entry":[]}', "test-secret"
    signature = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    assert CommunicationSystem.verify_meta_signature(raw, signature, secret)
    assert not CommunicationSystem.verify_meta_signature(raw, signature, "wrong")


def test_instagram_unified_login_discovers_and_stores_authorized_account(tmp_path, monkeypatch):
    secrets = SecretStore(tokens_dir=tmp_path / "tokens")
    system = CommunicationSystem(tmp_path, config=CommunicationConfig(), secrets=secrets)
    monkeypatch.setenv("INSTAGRAM_APP_ID", "app-id")
    monkeypatch.setenv("INSTAGRAM_APP_SECRET", "app-secret")
    monkeypatch.setenv("INSTAGRAM_UNIFIED_LOGIN_CONFIG_ID", "unified-config-id")
    monkeypatch.setenv("INSTAGRAM_OAUTH_REDIRECT_URI", "https://vesper.example/oauth/instagram/callback")
    url = system.instagram_authorization_url()
    query = parse_qs(urlparse(url).query)
    assert url.startswith("https://www.facebook.com/dialog/oauth?")
    assert query["client_id"] == ["app-id"]
    assert query["config_id"] == ["unified-config-id"]
    assert query["response_type"] == ["code"]
    assert query["override_default_response_type"] == ["true"]
    assert "scope" not in query

    def graph_reply(req):
        url = req.full_url
        if "/oauth/access_token?" in url:
            assert "/v27.0/oauth/access_token?" in url
            return {"access_token": "token", "business_id": "business-1", "token_type": "system_user"}
        if "/owned_instagram_assets?" in url:
            return {"data": [{"id": "178", "username": "vesper_business"}]}
        if "/client_instagram_assets?" in url:
            return {"data": []}
        if "/me/accounts?" in url:
            return {"data": [{"id": "page-1", "access_token": "page-token", "instagram_business_account": {"id": "178", "username": "vesper_business"}}]}
        if "/debug_token?" in url:
            return {"data": {"is_valid": True, "scopes": ["pages_read_engagement", "pages_manage_metadata", "pages_messaging", "instagram_basic", "instagram_manage_messages"]}}
        raise AssertionError(url)

    monkeypatch.setattr(system, "_json_request", graph_reply)
    connected = system.complete_instagram_authorization("code", query["state"][0])
    assert connected == {"connected": True, "account_id": "178", "username": "vesper_business"}
    assert system.instagram_connection()["username"] == "vesper_business"


def test_instagram_unified_login_requires_config_id(tmp_path, monkeypatch):
    system = _system(tmp_path, [])
    monkeypatch.setenv("INSTAGRAM_APP_ID", "app-id")
    monkeypatch.setenv("INSTAGRAM_OAUTH_REDIRECT_URI", "https://vesper.example/oauth/instagram/callback")
    monkeypatch.delenv("INSTAGRAM_UNIFIED_LOGIN_CONFIG_ID", raising=False)
    with pytest.raises(RuntimeError, match="INSTAGRAM_UNIFIED_LOGIN_CONFIG_ID"):
        system.instagram_authorization_url()


def test_meta_oauth_exchange_error_is_diagnostic_and_redacted(tmp_path, monkeypatch):
    system = _system(tmp_path, [])
    monkeypatch.setenv("INSTAGRAM_APP_ID", "app-id")
    monkeypatch.setenv("INSTAGRAM_APP_SECRET", "app-secret")
    monkeypatch.setenv("INSTAGRAM_UNIFIED_LOGIN_CONFIG_ID", "config-id")
    monkeypatch.setenv("INSTAGRAM_OAUTH_REDIRECT_URI", "https://vesper.example/oauth/instagram/callback")
    state = parse_qs(urlparse(system.instagram_authorization_url()).query)["state"][0]
    response = BytesIO(b'{"error":{"message":"Invalid authorization code","type":"OAuthException","code":100,"error_subcode":123}}')
    monkeypatch.setattr(system, "_json_request", lambda _req: (_ for _ in ()).throw(HTTPError("https://graph.facebook.com/oauth/access_token?code=secret-code", 400, "Bad Request", {}, response)))
    with pytest.raises(MetaOAuthExchangeError, match="OAuthException 100, subcode 123") as caught:
        system.complete_instagram_authorization("secret-code", state)
    assert "secret-code" not in str(caught.value)
    assert "app-secret" not in str(caught.value)


def test_system_user_token_uses_debug_token_for_instagram_asset_discovery(tmp_path, monkeypatch):
    secrets = SecretStore(tokens_dir=tmp_path / "tokens")
    system = CommunicationSystem(tmp_path, config=CommunicationConfig(), secrets=secrets)
    monkeypatch.setenv("INSTAGRAM_APP_ID", "app-id")
    monkeypatch.setenv("INSTAGRAM_APP_SECRET", "app-secret")
    monkeypatch.setenv("INSTAGRAM_UNIFIED_LOGIN_CONFIG_ID", "config-id")
    monkeypatch.setenv("INSTAGRAM_OAUTH_REDIRECT_URI", "https://vesper.example/oauth/instagram/callback")
    state = parse_qs(urlparse(system.instagram_authorization_url()).query)["state"][0]

    def graph_reply(req):
        url = req.full_url
        if "/oauth/access_token?" in url:
            return {"access_token": "system-token", "token_type": "system_user"}
        if "/debug_token?" in url:
            if "input_token=page-token" in url:
                return {"data": {"is_valid": True, "scopes": ["pages_read_engagement", "pages_manage_metadata", "pages_messaging", "instagram_basic", "instagram_manage_messages"]}}
            return {"data": {"is_valid": True, "user_id": "system-user", "granular_scopes": [{"scope": "instagram_manage_messages", "target_ids": ["ig-asset"]}]}}
        if "/assigned_instagram_accounts?" in url:
            return {"data": []}
        if "/ig-asset?" in url:
            return {"id": "ig-asset", "ig_user_id": "178", "ig_username": "vesper_business"}
        if "/me/accounts?" in url:
            return {"data": [{"id": "page-1", "access_token": "page-token", "instagram_business_account": {"id": "178", "username": "vesper_business"}}]}
        raise AssertionError(url)

    monkeypatch.setattr(system, "_json_request", graph_reply)
    connected = system.complete_instagram_authorization("code", state)
    assert connected == {"connected": True, "account_id": "178", "username": "vesper_business"}


def test_instagram_conversations_uses_page_id_and_page_token(tmp_path, monkeypatch):
    secrets = SecretStore(tokens_dir=tmp_path / "tokens")
    secrets.save_oauth("instagram", {"access_token": "system-token", "account_id": "ig-id", "username": "business", "page_id": "page-id", "page_access_token": "page-token"})
    system = CommunicationSystem(tmp_path, config=CommunicationConfig(), secrets=secrets)
    captured = []
    def graph_reply(req):
        captured.append(req.full_url)
        return {"data": [{"id": "conversation-id", "participants": {"data": []}}]}
    monkeypatch.setattr(system, "_json_request", graph_reply)
    assert system.instagram_conversations() == [{"id": "conversation-id", "participants": {"data": []}}]
    assert "/page-id/conversations?" in captured[0]
    assert "platform=INSTAGRAM" in captured[0]
    assert "access_token=page-token" in captured[0]


def test_meta_get_retries_timeout_with_bounded_backoff(tmp_path, monkeypatch):
    system = _system(tmp_path, [])
    calls, sleeps = [], []
    def graph_reply(_req):
        calls.append(1)
        if len(calls) < 2:
            raise TimeoutError("simulated network timeout")
        return {"data": []}
    monkeypatch.setattr(system, "_json_request", graph_reply)
    monkeypatch.setattr("vesper_os.communications.system.time.sleep", sleeps.append)
    assert system._meta_get("https://graph.facebook.com/v27.0/page/conversations", {}, "capability test") == {"data": []}
    assert len(calls) == 2
    assert sleeps == [0.5]


def test_meta_get_does_not_retry_permission_error(tmp_path, monkeypatch):
    system = _system(tmp_path, [])
    calls = []
    response = BytesIO(b'{"error":{"message":"Permissions error","type":"OAuthException","code":200}}')
    def graph_reply(_req):
        calls.append(1)
        raise HTTPError("https://graph.facebook.com/v27.0/page/conversations", 400, "Bad Request", {}, response)
    monkeypatch.setattr(system, "_json_request", graph_reply)
    with pytest.raises(MetaOAuthExchangeError, match="OAuthException 200"):
        system._meta_get("https://graph.facebook.com/v27.0/page/conversations", {}, "capability test")
    assert len(calls) == 1


def test_instagram_connection_without_page_token_is_not_messaging_ready(tmp_path):
    secrets = SecretStore(tokens_dir=tmp_path / "tokens")
    secrets.save_oauth("instagram", {"access_token": "system-token", "account_id": "ig-id", "username": "business"})
    system = CommunicationSystem(tmp_path, config=CommunicationConfig(), secrets=secrets)
    assert system.configured("instagram")[0] is False


def test_existing_instagram_profile_can_migrate_to_page_messaging_token(tmp_path, monkeypatch):
    secrets = SecretStore(tokens_dir=tmp_path / "tokens")
    secrets.save_oauth("instagram", {"access_token": "system-token", "account_id": "ig-id", "username": "business"})
    system = CommunicationSystem(tmp_path, config=CommunicationConfig(), secrets=secrets)
    monkeypatch.setenv("INSTAGRAM_APP_ID", "app-id")
    monkeypatch.setenv("INSTAGRAM_APP_SECRET", "app-secret")
    def graph_reply(req):
        if "/debug_token?" in req.full_url:
            return {"data": {"is_valid": True, "scopes": ["pages_read_engagement", "pages_manage_metadata", "pages_messaging", "instagram_basic", "instagram_manage_messages"]}}
        return {"data": [{"id": "page-id", "access_token": "page-token", "instagram_business_account": {"id": "ig-id"}}]}
    monkeypatch.setattr(system, "_json_request", graph_reply)
    assert system.refresh_instagram_page_access()["messaging_ready"] is True
    assert system.configured("instagram")[0] is True


def test_page_token_missing_scopes_is_not_messaging_ready(tmp_path, monkeypatch):
    secrets = SecretStore(tokens_dir=tmp_path / "tokens")
    secrets.save_oauth("instagram", {"access_token": "system-token", "account_id": "ig-id", "username": "business"})
    system = CommunicationSystem(tmp_path, config=CommunicationConfig(), secrets=secrets)
    monkeypatch.setenv("INSTAGRAM_APP_ID", "app-id")
    monkeypatch.setenv("INSTAGRAM_APP_SECRET", "app-secret")
    def graph_reply(req):
        if "/debug_token?" in req.full_url:
            return {"data": {"is_valid": True, "scopes": ["instagram_basic", "instagram_manage_messages"]}}
        return {"data": [{"id": "page-id", "access_token": "page-token", "instagram_business_account": {"id": "ig-id"}}]}
    monkeypatch.setattr(system, "_json_request", graph_reply)
    refreshed = system.refresh_instagram_page_access()
    assert refreshed["messaging_ready"] is False
    assert "pages_messaging" in refreshed["missing_messaging_permissions"]
    assert system.configured("instagram")[0] is False
