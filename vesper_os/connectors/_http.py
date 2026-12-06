"""Tiny shared HTTP helper for REST-based connectors.

Centralizes the ``requests`` import (so connector discovery stays cheap), JSON
error handling, and a uniform way to turn an HTTP failure into a readable
message. Connectors construct one :class:`HttpClient` in ``on_load``.
"""

from __future__ import annotations

from typing import Any


class HttpError(Exception):
    pass


class HttpClient:
    def __init__(self, base_url: str = "", headers: dict | None = None, timeout: int = 30):
        import requests

        self._requests = requests
        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()
        if headers:
            self.session.headers.update(headers)
        self.timeout = timeout

    def _url(self, path: str) -> str:
        if path.startswith(("http://", "https://")):
            return path
        return f"{self.base_url}/{path.lstrip('/')}"

    def request(self, method: str, path: str, **kw) -> Any:
        kw.setdefault("timeout", self.timeout)
        resp = self.session.request(method, self._url(path), **kw)
        if resp.status_code >= 400:
            detail = ""
            try:
                detail = resp.json()
            except Exception:  # noqa: BLE001
                detail = resp.text[:300]
            raise HttpError(f"{method} {path} → {resp.status_code}: {detail}")
        if resp.content and "application/json" in resp.headers.get("content-type", ""):
            return resp.json()
        return resp.text

    def get(self, path: str, **kw):
        return self.request("GET", path, **kw)

    def post(self, path: str, **kw):
        return self.request("POST", path, **kw)

    def put(self, path: str, **kw):
        return self.request("PUT", path, **kw)

    def patch(self, path: str, **kw):
        return self.request("PATCH", path, **kw)

    def delete(self, path: str, **kw):
        return self.request("DELETE", path, **kw)
