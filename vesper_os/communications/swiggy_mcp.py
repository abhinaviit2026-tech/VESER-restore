"""Official Swiggy OAuth and MCP for the local, single-owner Vesper desktop."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx


SERVERS = {"food": "food", "instamart": "im", "dineout": "dineout", "scenes": "scenes"}
OAUTH_SCOPE = "mcp:tools mcp:resources"
TRANSACTIONS = {
    "place_food_order", "checkout", "book_table", "place_event_order",
    "confirm_order", "check_payment_status",
}
TOOLS = {
    "food": set("get_addresses search_restaurants get_restaurant_menu search_menu update_food_cart get_food_cart fetch_food_coupons apply_food_coupon flush_food_cart get_payment_options place_food_order get_food_orders get_food_order_details get_food_delivery_status track_food_order".split()),
    "instamart": set("get_addresses search_products get_cart update_cart clear_cart your_go_to_items get_payment_options checkout get_orders get_delivery_status track_order".split()),
    "dineout": set("search_restaurants_dineout get_restaurant_details get_available_slots get_booking_status create_cart get_payment_options book_table".split()),
    "scenes": set("get_saved_locations search_events discover_events get_events_collection get_event_details get_event_venue_info list_event_shows create_event_cart get_event_cart get_payment_options place_event_order get_event_booking_status".split()),
}
CARTS = {"food": "get_food_cart", "instamart": "get_cart", "scenes": "get_event_cart"}
EVENTS = {
    "search_restaurants": "shopping.search.completed", "search_menu": "shopping.search.completed",
    "search_restaurants_dineout": "shopping.search.completed", "search_events": "shopping.search.completed",
    "discover_events": "shopping.search.completed", "search_products": "shopping.search.completed",
    "get_restaurant_menu": "shopping.menu.loaded", "get_restaurant_details": "shopping.restaurant.selected",
    "get_event_details": "shopping.product.selected", "get_payment_options": "shopping.checkout.ready",
}


class SwiggyError(RuntimeError):
    pass


def read_result(result: dict):
    structured = result.get("structuredContent")
    if not structured:
        for item in result.get("content", []):
            if item.get("type") != "text":
                continue
            try:
                candidate = json.loads(item.get("text", ""))
            except ValueError:
                continue
            if isinstance(candidate, dict):
                structured = candidate
                break
    if result.get("isError") or (isinstance(structured, dict) and structured.get("success") is False):
        error = (structured or {}).get("error", {})
        raise SwiggyError(f"Swiggy rejected the tool call ({error.get('code', 'tool error') if isinstance(error, dict) else 'tool error'}).")
    if structured is not None:
        return structured
    # Text summaries may be rendered as text; exclude HTML widgets and resources.
    return {"summary": [item["text"] for item in result.get("content", [])
                        if item.get("type") == "text" and isinstance(item.get("text"), str)]}


class SwiggyMCP:
    def __init__(self, root: Path, emit):
        self.path = root / "runtime" / "swiggy-session.dpapi"
        self.host = ("https://mcp-staging.swiggy.com" if os.getenv("SWIGGY_ENV") == "staging"
                     else "https://mcp.swiggy.com")
        self.port = int(os.getenv("SWIGGY_CALLBACK_PORT", "8793"))
        self.redirect = f"http://localhost:{self.port}/swiggy/callback"
        self.emit = emit
        self.oauth_lock = threading.RLock()
        self.operation_lock = threading.RLock()
        self.state_lock = threading.Lock()
        self.listener = None
        self.pending_login = None
        self.auth_error = ""
        self.session = None
        self.catalog = {}
        self._last_tool = None
        self._widget_view = None
        self._widget_resources = {}
        self.data = {"active": False, "event": "", "server": "food", "tool": "", "result": None,
                     "confirmation": None, "error": "", "revision": 0}

    def _load(self):
        import win32crypt
        if self.session is None:
            self.session = {}
            if self.path.is_file():
                secret = win32crypt.CryptUnprotectData(self.path.read_bytes(), None, None, None, 1)[1]
                record = json.loads(secret)
                if record.get("host") == self.host:
                    self.session = record
        return self.session

    def _save(self, record):
        import win32crypt
        record = {**record, "host": self.host}
        secret = win32crypt.CryptProtectData(json.dumps(record).encode(), "Vesper Swiggy", None, None, None, 1)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_bytes(secret)
        os.replace(temp, self.path)
        self.session = record

    def status(self):
        with self.oauth_lock:
            session = self._load()
            return {"connected": bool(session.get("refresh_token") or session.get("expires_at", 0) > time.time()),
                    "connecting": bool(self.pending_login and self.pending_login["expires"] > time.time()),
                    "redirect": self.redirect, "error": self.auth_error, "servers": list(SERVERS)}

    def _post_auth(self, path, body):
        response = httpx.post(self.host + path, json=body, timeout=15)
        if response.is_error:
            try:
                code = response.json().get("error", "")
            except ValueError:
                code = ""
            if not isinstance(code, str) or not code.replace("_", "").isalnum():
                code = "request_rejected"
            raise SwiggyError(f"Swiggy {path} returned HTTP {response.status_code} ({code}).")
        return response.json()

    def begin_connect(self):
        if os.name != "nt":
            raise SwiggyError("Connect Swiggy on the Vesper Windows PC to use encrypted account storage.")
        with self.oauth_lock:
            record = self._load()
            self.auth_error = ""
            if not self.listener:
                self._listen()
            if record.get("redirect") == self.redirect and record.get("client_id"):
                registration = record
            else:
                try:
                    registration = self._post_auth("/auth/register", {
                        "client_name": "VESPER", "redirect_uris": [self.redirect],
                        "grant_types": ["authorization_code", "refresh_token"],
                        "response_types": ["code"], "token_endpoint_auth_method": "none",
                        "scope": OAUTH_SCOPE,
                    })
                    self._save({"client_id": registration["client_id"], "redirect": self.redirect})
                except SwiggyError as exc:
                    self.auth_error = f"{exc} If this callback is restricted, Swiggy must allowlist {self.redirect}."
                    raise SwiggyError(self.auth_error) from None
            state = secrets.token_urlsafe(32)
            verifier = secrets.token_urlsafe(48)
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
            client_id = registration["client_id"]
            self.pending_login = {"state": state, "verifier": verifier, "client_id": client_id,
                                  "expires": time.time() + 600}
            query = urlencode({"response_type": "code", "client_id": client_id, "redirect_uri": self.redirect,
                               "code_challenge": challenge, "code_challenge_method": "S256", "state": state,
                               "scope": OAUTH_SCOPE})
            return self.host + "/auth/authorize?" + query

    def _listen(self):
        integration = self

        class Callback(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                return

            def do_GET(self):
                url = urlsplit(self.path)
                if url.path != "/swiggy/callback" or self.headers.get("Host") != f"localhost:{integration.port}":
                    self.send_error(404)
                    return
                query = {key: value[0] for key, value in parse_qs(url.query).items()}
                ok = integration._callback(query)
                self.send_response(200 if ok else 400)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(("Swiggy connected. Return to VESPER." if ok else
                                  "Swiggy sign-in could not finish. Return to VESPER Settings.").encode())

        self.listener = ThreadingHTTPServer(("127.0.0.1", self.port), Callback)
        threading.Thread(target=self.listener.serve_forever, daemon=True, name="swiggy-oauth").start()

    def _callback(self, query):
        with self.oauth_lock:
            pending = self.pending_login
            if not pending or pending["expires"] < time.time() or not secrets.compare_digest(
                query.get("state", ""), pending["state"]
            ):
                return False
            self.pending_login = None
            try:
                if "code" not in query:
                    raise SwiggyError("Swiggy sign-in was declined or did not return a code.")
                tokens = self._post_auth("/auth/token", {
                    "grant_type": "authorization_code", "code": query["code"],
                    "code_verifier": pending["verifier"], "redirect_uri": self.redirect, "client_id": pending["client_id"],
                })
                self._store_tokens(tokens, {"client_id": pending["client_id"], "redirect": self.redirect})
                self.auth_error = ""
                self.publish("shopping.account.connected", active=False, confirmation=None, result=None, error="")
                return True
            except Exception as exc:
                self.auth_error = str(exc) if isinstance(exc, SwiggyError) else "The Swiggy token exchange failed."
                return False

    def _store_tokens(self, tokens, previous):
        self._save({
            **previous, "access_token": tokens["access_token"],
            "refresh_token": tokens.get("refresh_token", previous.get("refresh_token")),
            "expires_at": time.time() + float(tokens.get("expires_in", 0)),
        })

    def _token(self, expired=None):
        with self.oauth_lock:
            record = self._load()
            if record.get("expires_at", 0) > time.time() + 30 and record.get("access_token") != expired:
                return record["access_token"]
            if not record.get("refresh_token"):
                raise SwiggyError("Connect Swiggy in Settings to continue.")
            try:
                tokens = self._post_auth("/auth/token", {
                    "grant_type": "refresh_token", "refresh_token": record["refresh_token"],
                    "client_id": record["client_id"],
                })
                self._store_tokens(tokens, record)
            except SwiggyError as exc:
                if "invalid_grant" in str(exc) or "HTTP 401" in str(exc):
                    self._save({"client_id": record["client_id"], "redirect": record["redirect"]})
                    raise SwiggyError("Swiggy authorization expired. Connect again in Settings.") from None
                raise
            return self.session["access_token"]

    def _rpc_session(self, server, requests, token):
        url = f"{self.host}/{SERVERS[server]}"
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"}
        with httpx.Client(headers=headers, timeout=25) as client:
            def send(method, params, request_id=None):
                packet = {"jsonrpc": "2.0", "method": method, "params": params}
                if request_id is not None:
                    packet["id"] = request_id
                with client.stream("POST", url, json=packet) as response:
                    response.raise_for_status()
                    if session := response.headers.get("Mcp-Session-Id"):
                        client.headers["Mcp-Session-Id"] = session
                    if request_id is None:
                        return None
                    if "text/event-stream" in response.headers.get("Content-Type", ""):
                        message = next((item for item in self._stream_events(response.iter_lines())
                                        if item.get("id") == request_id), None)
                    else:
                        message = json.loads(response.read())
                    if not isinstance(message, dict) or message.get("id") != request_id or "result" not in message:
                        raise SwiggyError("Swiggy MCP did not return a successful response.")
                    return message["result"]

            initialized = send("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                              "clientInfo": {"name": "VESPER", "version": "1.0"}}, 1)
            client.headers["MCP-Protocol-Version"] = initialized["protocolVersion"]
            send("notifications/initialized", {})
            try:
                return requests(send)
            finally:
                if client.headers.get("Mcp-Session-Id"):
                    try:
                        client.delete(url, timeout=3)
                    except httpx.HTTPError:
                        pass

    @staticmethod
    def _stream_events(lines):
        data = []
        for line in lines:
            if line.startswith("data:"):
                data.append(line[5:].lstrip())
            elif not line and data:
                yield json.loads("\n".join(data))
                data.clear()

    def _rpc(self, server, requests, transaction=False):
        token = self._token()
        try:
            return self._rpc_session(server, requests, token)
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            if code == 401 and not transaction:
                return self._rpc_session(server, requests, self._token(expired=token))
            if code == 429:
                delay = exc.response.headers.get("Retry-After", "")
                suffix = f" Wait {delay} seconds." if delay.isdecimal() else ""
                raise SwiggyError("Swiggy rate limited the request." + suffix) from None
            raise SwiggyError(f"Swiggy MCP returned HTTP {code}.") from None

    def discover(self, server):
        if server not in SERVERS:
            raise SwiggyError("Choose a valid Swiggy service.")
        def collect(send):
            cursor = None
            tools = []
            for index in range(20):
                page = send("tools/list", {"cursor": cursor} if cursor else {}, index + 2)
                tools.extend(page.get("tools", []))
                cursor = page.get("nextCursor")
                if not cursor:
                    break
            return tools
        with self.operation_lock:
            if server not in self.catalog:
                self.catalog[server] = {tool["name"]: tool for tool in self._rpc(server, collect)
                                        if tool.get("name") in TOOLS[server] | TRANSACTIONS}
            return list(self.catalog[server].values())

    def snapshot(self):
        with self.state_lock:
            return dict(self.data)

    def publish(self, event, **fields):
        with self.state_lock:
            if fields.get("active") is False:
                self._widget_view = None
                fields["widget_id"] = None
            self.data.update(fields, event=event, revision=self.data["revision"] + 1)
            payload = dict(self.data)
        self.emit({"type": "shopping_state", "shopping": payload})
        return payload

    def _call_tool(self, server, name, arguments, transaction=False):
        raw = self._rpc(server, lambda send: send(
            "tools/call", {"name": name, "arguments": arguments}, 2), transaction)
        result = read_result(raw)
        self._last_tool = raw
        return result

    def _publish_result(self, event, server, name, arguments, result, **fields):
        tool = self.catalog.get(server, {}).get(name, {})
        uri = tool.get("_meta", {}).get("ui", {}).get("resourceUri", "")
        view = None
        if isinstance(uri, str) and re.fullmatch(r"ui://widget/[A-Za-z0-9_.-]+\.html", uri) and self._last_tool:
            view = {"id": secrets.token_urlsafe(12), "server": server, "uri": uri,
                    "arguments": arguments, "result": self._last_tool}
        with self.state_lock:
            self._widget_view = view
        self.publish(event, result=result, widget_id=view["id"] if view else None, **fields)

    def widget(self, view_id):
        with self.state_lock:
            view = self._widget_view
            if not view or view["id"] != view_id or self.data.get("widget_id") != view_id or not self.data["active"]:
                raise SwiggyError("This Swiggy result is no longer open.")
        key = (view["server"], view["uri"])
        if key not in self._widget_resources:
            def get_resource(send):
                cursor = None
                for index in range(12):
                    page = send("resources/list", {"cursor": cursor} if cursor else {}, index + 2)
                    if any(item.get("uri") == view["uri"] for item in page.get("resources", [])):
                        return send("resources/read", {"uri": view["uri"]}, index + 15).get("contents", [])
                    cursor = page.get("nextCursor")
                    if not cursor:
                        break
                return []
            contents = self._rpc(view["server"], get_resource)
            resource = next((item for item in contents if item.get("uri") == view["uri"]
                             and item.get("mimeType", "").startswith("text/html")
                             and isinstance(item.get("text"), str) and len(item["text"]) < 1_500_000), None)
            if resource is None:
                raise SwiggyError("Swiggy did not make the official panel available for this result.")
            self._widget_resources[key] = {"html": resource["text"],
                                           "csp": resource.get("_meta", {}).get("ui", {}).get("csp", {})}
        return {**view, **self._widget_resources[key]}

    def widget_call(self, view_id, name, arguments):
        with self.operation_lock:
            with self.state_lock:
                view = self._widget_view
                if not view or view["id"] != view_id or self.data.get("widget_id") != view_id or not self.data["active"]:
                    raise SwiggyError("This Swiggy result is no longer open.")
            if name == "browse_restaurant_from_widget":
                if view["server"] != "food" or not isinstance(arguments, dict):
                    raise SwiggyError("This action requires a Swiggy Food restaurant result.")
                wanted = arguments.get("name")
                if not isinstance(wanted, str) or len(wanted) > 180:
                    raise SwiggyError("Select a restaurant from the current result.")
                payload = read_result(view["result"])
                data = payload.get("data", payload)
                results = data.get("restaurants", [])
                matches = {str(item["id"]) for item in results if isinstance(item, dict)
                           and item.get("id") and item.get("availabilityStatus") == "OPEN"
                           and str(item.get("name", "")).strip().casefold() == wanted.strip().casefold()}
                if len(matches) != 1:
                    raise SwiggyError("Select a single open restaurant from this Swiggy result.")
                location = {key: view["arguments"][key] for key in ("addressId", "latitude", "longitude")
                            if key in view["arguments"]}
                return self.call("food", "get_restaurant_menu",
                                 {"restaurantId": matches.pop(), **location}, return_raw=True)
            return self.call(view["server"], name, arguments, return_raw=True)

    def _cart(self, server, arguments):
        name = CARTS.get(server)
        if not name:
            return None
        schema = self.catalog[server].get(name, {}).get("inputSchema", {})
        context = dict(arguments)
        if "selectedAddressId" in context:
            context.setdefault("addressId", context["selectedAddressId"])
        provided = {key: context[key] for key in schema.get("properties", {}) if key in context}
        if not set(schema.get("required", ())) <= provided.keys():
            raise SwiggyError("The current Swiggy cart could not be validated for this transaction.")
        return self._call_tool(server, name, provided)

    def _location_for_search(self, server, name, arguments):
        if name not in {"search_restaurants", "search_menu", "get_restaurant_menu", "search_products", "search_events"}:
            return arguments
        if any(field in arguments for field in ("addressId", "latitude", "longitude")):
            return arguments
        location_tool = "get_saved_locations" if server == "scenes" else "get_addresses"
        if location_tool not in self.catalog[server]:
            return arguments
        payload = self._call_tool(server, location_tool, {})
        data = payload.get("data", payload)
        entries = data.get("locations" if server == "scenes" else "addresses") or []
        default_id = (data.get("resolution") or {}).get("defaultAddressId")
        if not default_id and entries:
            preferred = next((entry for entry in entries
                              if str(entry.get("addressCategory", "")).casefold() == "home"), entries[0])
            default_id = preferred.get("id")
        if default_id:
            return {**arguments, "addressId": default_id}
        if server == "scenes":
            raise SwiggyError("Choose a saved Swiggy location or enter latitude and longitude for Scenes.")
        return arguments

    def search_food_task(self, query, address_id, budget, quantity, add_to_cart):
        args = {"query": query}
        if address_id:
            args["addressId"] = address_id
        else:
            self.discover("food")
            args = self._location_for_search("food", "search_menu", args)
        if not args.get("addressId") and add_to_cart:
            raise SwiggyError("Choose the delivery address before adding food to the cart.")
        result = self.call("food", "search_menu", args)
        data = result.get("data", result)
        items = data.get("items") or []
        if not add_to_cart:
            return {"count": len(items)}
        words = re.findall(r"\w+", query.casefold())
        for item in items:
            name = str(item.get("name", ""))
            menu_id, restaurant_id = item.get("menu_item_id"), item.get("restaurant_id")
            if not menu_id or not restaurant_id or not all(word in name.casefold() for word in words):
                continue
            if not item.get("inStock") or item.get("hasVariants") or item.get("variations") or item.get("variantsV2"):
                continue
            if any(group.get("minAddons", 0) for group in item.get("addons") or []):
                continue
            if budget is not None:
                price = item.get("price")
                if not isinstance(price, (int, float)) or price * quantity > budget:
                    continue
            return {"name": name, "menu_id": str(menu_id), "restaurant_id": str(restaurant_id),
                    "restaurant_name": item.get("restaurant_name"), "address_id": args["addressId"], "count": len(items)}
        raise SwiggyError("Swiggy returned no exact in-stock match that fits this request without a choice of customizations.")

    def add_food_task(self, item, quantity):
        with self.operation_lock:
            args = {"addressId": item["address_id"]}
            cart = self.call("food", "get_food_cart", args)
            data = cart.get("data", cart)
            restaurant = data.get("restaurant") or {}
            items = data.get("items") or []
            if items and str(restaurant.get("id")) != item["restaurant_id"]:
                raise SwiggyError("The cart is from another restaurant. Confirm switching restaurants in Swiggy first.")
            # The Food update takes cart item quantities. Preserve existing unmodified lines.
            cart_items = []
            target_quantity = quantity
            for line in items:
                if line.get("variants") or line.get("addons") or line.get("variantsV2"):
                    raise SwiggyError("The current cart has customized items. Review it in Swiggy before editing.")
                menu_id = str(line.get("menu_item_id") or "")
                existing_quantity = line.get("quantity")
                if not menu_id or not isinstance(existing_quantity, int):
                    raise SwiggyError("Swiggy did not return enough information to preserve the current cart.")
                if menu_id == item["menu_id"]:
                    target_quantity += existing_quantity
                else:
                    cart_items.append({"menu_item_id": menu_id, "quantity": existing_quantity})
            cart_items.append({"menu_item_id": item["menu_id"], "quantity": target_quantity})
            args.update(restaurantId=item["restaurant_id"], cartItems=cart_items)
            if item.get("restaurant_name"):
                args["restaurantName"] = item["restaurant_name"]
            self.call("food", "update_food_cart", args)
            snapshot = self.snapshot()
            if snapshot.get("event") != "shopping.cart.loaded":
                raise SwiggyError("Swiggy could not verify the cart after updating it.")
            latest = snapshot["result"]
            lines = latest.get("data", latest).get("items") or []
            if not any(str(line.get("menu_item_id")) == item["menu_id"] and
                       line.get("quantity") == target_quantity for line in lines):
                raise SwiggyError("Swiggy could not verify the requested item and quantity in the cart.")
            return target_quantity

    @staticmethod
    def _signature(cart):
        return hashlib.sha256(json.dumps(cart, sort_keys=True).encode()).hexdigest()

    def call(self, server, name, arguments, *, return_raw=False):
        if not isinstance(arguments, dict) or len(json.dumps(arguments)) > 16000:
            raise SwiggyError("Use a small JSON object of Swiggy arguments.")
        if server not in SERVERS or name not in TOOLS[server] | TRANSACTIONS:
            raise SwiggyError("This Swiggy tool is unavailable in VESPER.")
        with self.operation_lock:
            if not self.snapshot()["active"]:
                self.publish("shopping.session.started", active=True, server=server, error="")
            self.discover(server)
            tool = self.catalog[server].get(name)
            if not tool:
                raise SwiggyError("Swiggy did not expose this tool for your account.")
            schema = tool.get("inputSchema", {})
            missing = set(schema.get("required", ())) - arguments.keys()
            if missing:
                raise SwiggyError("Swiggy requires: " + ", ".join(sorted(missing)) + ".")
            if name in TRANSACTIONS:
                if name in {"place_food_order", "checkout"} and not arguments.get("paymentMethod"):
                    raise SwiggyError("Select an available payment method from Swiggy before requesting confirmation.")
                cart = self._cart(server, arguments) if name in {"place_food_order", "checkout", "place_event_order"} else None
                pending = {"id": secrets.token_urlsafe(18), "server": server, "tool": name, "arguments": arguments,
                           "cart": cart, "expires": time.time() + 120}
                self.publish("shopping.confirmation.required", tool=name, server=server, confirmation=pending,
                             result=cart, widget_id=None)
                message = "Confirm the exact order, booking or payment in the VESPER panel."
                if return_raw:
                    return {"content": [{"type": "text", "text": message}]}
                return {"confirmation_required": True, "cart": cart, "message": message}

            query = arguments.get("query") or arguments.get("searchQuery")
            self.publish("shopping.search.started" if name.startswith("search") else "shopping.operation.started",
                         tool=name, server=server, error="", query=query if isinstance(query, str) else None,
                         selectedId=None)
            if name == "get_restaurant_menu":
                self.publish("shopping.restaurant.selected", selectedId=arguments.get("restaurantId"))
            arguments = self._location_for_search(server, name, arguments)
            self._last_tool = None
            result = self._call_tool(server, name, arguments)
            raw = self._last_tool
            event = EVENTS.get(name)
            if event is None:
                event = ("shopping.tracking.updated" if "status" in name or name.startswith("track") else
                         "shopping.cart.updated" if "cart" in name or "coupon" in name else "shopping.operation.completed")
            fields = {}
            if event == "shopping.cart.updated":
                fields["confirmation"] = None
            self._publish_result(event, server, name, arguments, result, **fields)
            if name in {"update_food_cart", "update_cart", "apply_food_coupon"}:
                try:
                    cart = self._cart(server, arguments)
                except (SwiggyError, httpx.HTTPError):
                    cart = None
                if cart is not None:
                    cart_name = CARTS[server]
                    self._publish_result("shopping.cart.loaded", server, cart_name, {}, cart)
            if return_raw:
                return raw or {"structuredContent": result, "content": []}
            return result

    def confirm(self, approval_id, accepted):
        with self.operation_lock:
            pending = self.snapshot()["confirmation"]
            if not pending or not secrets.compare_digest(str(approval_id), pending["id"]) or pending["expires"] < time.time():
                raise SwiggyError("There is no matching current confirmation. Review the latest details again.")
            self.publish("shopping.confirmation.closed", confirmation=None)
            if accepted is not True:
                return {"cancelled": True}
            server, name, arguments = pending["server"], pending["tool"], pending["arguments"]
            if pending["cart"] is not None and self._signature(self._cart(server, arguments)) != self._signature(pending["cart"]):
                raise SwiggyError("The Swiggy cart changed. Review the updated cart before confirming again.")
            if name == "confirm_order":
                previous = getattr(self, "payment_verified", None)
                if not previous or previous != (server, arguments.get("orderId")):
                    raise SwiggyError("Confirm payment status for this exact order first.")
                self.payment_verified = None
            self.publish("shopping.order.submitted", tool=name, server=server)
            result = self._call_tool(server, name, arguments, transaction=True)
            data = result.get("data", result) if isinstance(result, dict) else {}
            outcome = str(data.get("status") or data.get("orderStatus") or "").upper() if isinstance(data, dict) else ""
            confirmed = isinstance(data, dict) and data.get("confirmed") is True
            if name == "check_payment_status":
                order_id = arguments.get("orderId")
                self.payment_verified = ((server, order_id) if order_id and isinstance(data, dict)
                                         and data.get("isTerminalSuccess") is True and not confirmed else None)
            event = ("shopping.order.confirmed" if confirmed or outcome in {"CONFIRMED", "PLACED", "BOOKED", "ORDER_PLACED"}
                     else "shopping.order.status")
            self._publish_result(event, server, name, arguments, result)
            return result
