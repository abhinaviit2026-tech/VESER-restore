import json
import os
import time
from unittest.mock import Mock

import httpx
import pytest

from vesper_os.communications.swiggy_mcp import SwiggyError, SwiggyMCP


def test_discovery_and_search_uses_official_mcp_transport(tmp_path, monkeypatch):
    received = []

    def upstream(request):
        assert request.url.host == "mcp.swiggy.com"
        assert request.url.path == "/food"
        assert request.headers["Authorization"] == "Bearer test-access"
        if request.method == "DELETE":
            return httpx.Response(204)
        packet = json.loads(request.content)
        method, params = packet["method"], packet["params"]
        received.append(method)
        if method == "initialize":
            return httpx.Response(200, headers={"Mcp-Session-Id": "testing"}, json={
                "jsonrpc": "2.0", "id": packet["id"], "result": {"protocolVersion": "2025-11-25"},
            })
        assert request.headers["Mcp-Session-Id"] == "testing"
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "tools/list":
            result = {"tools": [{"name": "search_restaurants", "inputSchema": {"required": ["query"]}}]}
        else:
            assert params["arguments"] == {"query": "pizza"}
            result = {"structuredContent": {"success": True, "data": {"results": [{"name": "Test listing"}]}}}
        content = json.dumps({"jsonrpc": "2.0", "id": packet["id"], "result": result})
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, text=f"data: {content}\n\n")

    original = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **params: original(transport=httpx.MockTransport(upstream), **params))
    monkeypatch.delenv("SWIGGY_ENV", raising=False)
    events = []
    service = SwiggyMCP(tmp_path, events.append)
    monkeypatch.setattr(service, "_token", lambda: "test-access")
    result = service.call("food", "search_restaurants", {"query": "pizza"})
    assert result["data"]["results"][0]["name"] == "Test listing"
    assert received == ["initialize", "notifications/initialized", "tools/list",
                        "initialize", "notifications/initialized", "tools/call"]
    assert [event["shopping"]["event"] for event in events] == [
        "shopping.session.started", "shopping.search.started", "shopping.search.completed",
    ]


def test_checkout_requires_current_cart_and_one_time_confirmation(tmp_path, monkeypatch):
    service = SwiggyMCP(tmp_path, lambda _: None)
    schema = {"inputSchema": {"properties": {"addressId": {}}, "required": ["addressId"]}}
    service.catalog["food"] = {"get_food_cart": schema, "place_food_order": schema}
    cart = {"data": {"total": 380}}
    def upstream(server, name, arguments, transaction=False):
        if name == "get_food_cart":
            return {"data": dict(cart["data"])}
        assert transaction is True
        return {"data": {"status": "PENDING_PAYMENT"}}
    call = Mock(side_effect=upstream)
    monkeypatch.setattr(service, "_call_tool", call)
    args = {"addressId": "saved-test-address", "paymentMethod": "COD"}
    assert service.call("food", "place_food_order", args)["confirmation_required"]
    first = service.snapshot()["confirmation"]["id"]
    assert all(entry.args[1] == "get_food_cart" for entry in call.call_args_list)
    with pytest.raises(SwiggyError, match="no matching"):
        service.confirm("incorrect", True)
    cart["data"]["total"] = 420
    with pytest.raises(SwiggyError, match="cart changed"):
        service.confirm(first, True)
    assert all(entry.args[1] == "get_food_cart" for entry in call.call_args_list)
    service.call("food", "place_food_order", args)
    second = service.snapshot()["confirmation"]["id"]
    assert service.confirm(second, True)["data"]["status"] == "PENDING_PAYMENT"
    assert service.snapshot()["event"] == "shopping.order.status"
    with pytest.raises(SwiggyError, match="no matching"):
        service.confirm(second, True)
    assert sum(entry.args[1] == "place_food_order" for entry in call.call_args_list) == 1


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_oauth_state_expiry_refresh_and_encrypted_reload(tmp_path, monkeypatch):
    service = SwiggyMCP(tmp_path, lambda _: None)
    service.pending_login = {"state": "expected-state", "client_id": "test-client",
                             "verifier": "test-verifier", "expires": time.time() + 10}
    exchange = Mock(side_effect=[
        {"access_token": "expired-test-access", "refresh_token": "test-refresh", "expires_in": 0},
        {"access_token": "fresh-test-access", "refresh_token": "rotated-refresh", "expires_in": 300},
    ])
    monkeypatch.setattr(service, "_post_auth", exchange)
    assert not service._callback({"state": "other-state", "code": "invalid"})
    exchange.assert_not_called()
    assert service._callback({"state": "expected-state", "code": "test-code"})
    assert service._token() == "fresh-test-access"
    assert exchange.call_args.args[1]["grant_type"] == "refresh_token"
    assert b"fresh-test-access" not in service.path.read_bytes()
    assert SwiggyMCP(tmp_path, lambda _: None)._token() == "fresh-test-access"


def test_food_agent_search_then_add_keeps_existing_cart_and_loads_official_widget(tmp_path, monkeypatch):
    service = SwiggyMCP(tmp_path, lambda _: None)
    uri = "ui://widget/food-cart.html"
    service.catalog["food"] = {
        "search_menu": {"name": "search_menu"},
        "get_food_cart": {"name": "get_food_cart", "_meta": {"ui": {"resourceUri": uri}},
                          "inputSchema": {"properties": {"addressId": {}}}},
        "update_food_cart": {"name": "update_food_cart"},
    }
    lines = [{"menu_item_id": "existing", "quantity": 1}]
    called = []

    def upstream(server, run, transaction=False):
        assert server == "food" and not transaction
        def response(method, params, _request_id):
            if method == "resources/list":
                return {"resources": [{"uri": uri}]}
            if method == "resources/read":
                assert params["uri"] == uri
                return {"contents": [{"uri": uri, "mimeType": "text/html;profile=mcp-app", "text": "<html>Test</html>"}]}
            name, args = params["name"], params["arguments"]
            called.append(name)
            if name == "search_menu":
                data = {"items": [{"menu_item_id": "pizza", "restaurant_id": "verified-restaurant",
                                   "name": "Pizza Margherita", "price": 150, "inStock": 1}]}
            else:
                if name == "update_food_cart":
                    assert args["cartItems"] == [{"menu_item_id": "existing", "quantity": 1},
                                                 {"menu_item_id": "pizza", "quantity": 2}]
                    lines[:] = args["cartItems"]
                data = {"restaurant": {"id": "verified-restaurant"}, "items": list(lines)}
            return {"structuredContent": {"success": True, "data": data}}
        return run(response)

    monkeypatch.setattr(service, "_rpc", upstream)
    match = service.search_food_task("pizza", "test-address", 350, 2, True)
    assert service.add_food_task(match, 2) == 2
    assert called == ["search_menu", "get_food_cart", "update_food_cart", "get_food_cart"]
    live = service.snapshot()
    assert live["event"] == "shopping.cart.loaded"
    widget = service.widget(live["widget_id"])
    assert widget["html"] == "<html>Test</html>"
    assert widget["result"]["structuredContent"]["data"]["items"] == lines
    service.publish("shopping.session.closed", active=False)
    with pytest.raises(SwiggyError, match="no longer open"):
        service.widget_call(live["widget_id"], "get_food_cart", {})
