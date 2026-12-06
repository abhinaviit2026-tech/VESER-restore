"""Visible Chrome windows for the two official social inboxes."""

from __future__ import annotations

import ctypes
import itertools
import json
import os
import re
import subprocess
import threading
import time
from ctypes import wintypes
from pathlib import Path


URLS = {
    "instagram": "https://www.instagram.com/direct/inbox/",
    "whatsapp": "https://web.whatsapp.com/",
}

SERVICE = r"instagram|insta|whats\s*app"
_SIDE = r"(?:\s+side)?(?:\s+(?:me|mein|pe|par|में|पे|पर))?"
_OPEN = r"open|kholo|kholna|खोलो|खोलना"
_TAB_ID = re.compile(r"[A-Fa-f0-9]{32}")


def signed_in_chrome() -> tuple[str, str]:
    """Read Chrome's user-approved loopback debugging endpoint, without changing its settings."""
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        raise RuntimeError("Signed-in Chrome is available from the Windows desktop.")
    port_file = Path(local) / "Google" / "Chrome" / "User Data" / "DevToolsActivePort"
    try:
        port_text, name = port_file.read_text(encoding="utf-8").splitlines()[:2]
        port = int(port_text)
        if not 1 <= port <= 65535 or not re.fullmatch(r"/devtools/browser/[a-fA-F0-9-]+", name):
            raise ValueError("invalid Chrome debugging endpoint")
    except (OSError, ValueError):
        raise RuntimeError("Already signed-in Chrome mein chrome://inspect/#remote-debugging par Allow remote debugging enable karo.") from None
    address = f"127.0.0.1:{port}"
    return address, f"ws://{address}{name}"


class SignedInSocialWindows:
    """Use only targets created for Vesper in the user's approved Chrome session."""

    def __init__(self):
        self.targets: dict[str, str] = {}

    def show(self, apps: dict[str, str]) -> dict[str, str]:
        import websocket

        _, endpoint = signed_in_chrome()
        try:
            ws = websocket.create_connection(endpoint, timeout=4, suppress_origin=True)
        except (OSError, websocket.WebSocketException):
            raise RuntimeError("Chrome ki remote debugging connection ko Allow karo, phir command repeat karo.") from None
        counter = itertools.count(1)

        def call(method, **params):
            number = next(counter)
            ws.send(json.dumps({"id": number, "method": method, "params": params}))
            while True:
                reply = json.loads(ws.recv())
                if reply.get("id") == number:
                    if "error" in reply:
                        raise RuntimeError(f"Chrome could not {method.rsplit('.', 1)[-1]}.")
                    return reply.get("result", {})

        try:
            live = {row["targetId"] for row in call("Target.getTargets")["targetInfos"] if row["type"] == "page"}
            work = wintypes.RECT()
            if not ctypes.windll.user32.SystemParametersInfoW(48, 0, ctypes.byref(work), 0):
                raise RuntimeError("Windows screen area is unavailable.")
            width, height = work.right - work.left, work.bottom - work.top
            half = width // 2
            for side, platform in apps.items():
                target = self.targets.get(platform)
                if target not in live:
                    target = call("Target.createTarget", url=URLS[platform], newWindow=True)["targetId"]
                    self.targets[platform] = target
                window = call("Browser.getWindowForTarget", targetId=target)
                window_id = window["windowId"]
                if side == "full":
                    call("Browser.setWindowBounds", windowId=window_id, bounds={"windowState": "fullscreen"})
                else:
                    if window["bounds"]["windowState"] != "normal":
                        call("Browser.setWindowBounds", windowId=window_id, bounds={"windowState": "normal"})
                    bounds = {"left": work.left + (half if side == "right" else 0), "top": work.top,
                              "width": half if side == "left" else width - half, "height": height}
                    call("Browser.setWindowBounds", windowId=window_id, bounds=bounds)
                call("Target.activateTarget", targetId=target)
            return {platform: self.targets[platform] for platform in apps.values()}
        finally:
            ws.close()

    def is_open(self, platform: str) -> bool:
        if not self.targets.get(platform):
            return False
        import urllib.request
        try:
            address, _ = signed_in_chrome()
            with urllib.request.urlopen(f"http://{address}/json/list", timeout=2) as reply:
                return any(row.get("id") == self.targets[platform] for row in json.load(reply))
        except (OSError, ValueError, RuntimeError):
            return False


def platform_name(value: str) -> str:
    return "instagram" if value.casefold().startswith("insta") else "whatsapp"


def parse_open(text: str) -> tuple[dict[str, str], str] | None:
    """Require an explicit open command and keep the following chat text intact."""
    text = re.sub(r"^(?:hey\s+)?vesper[,\s]+", "", text.strip(), flags=re.I)
    text = re.sub(r"^ओपन\s+", "open ", text)
    open_match = re.search(rf"(?:\b(?:open|kholo|kholna)\b|खोलो|खोलना)", text, re.I)
    if not open_match:
        return None
    sides = {}
    rest = text
    for match in re.finditer(
        rf"(?P<leading>\b(?:left|right))\b{_SIDE}\s+(?:(?:{_OPEN})\s+)?(?P<app1>{SERVICE})\b"
        rf"|(?P<app2>\b(?:{SERVICE}))\b\s+(?:on\s+(?:the\s+)?)?(?P<trailing>left|right)\b{_SIDE}",
        text, re.I,
    ):
        side = (match["leading"] or match["trailing"]).casefold()
        if side in sides:
            return None
        sides[side] = platform_name(match["app1"] or match["app2"])
        rest = text[match.end():]
    if len(sides) == 2 and len(set(sides.values())) == 2:
        rest = re.sub(rf"^\s*(?:{_OPEN})(?=\s|[,.;]|$)", "", rest, flags=re.I)
        return sides, rest.lstrip(" ,.;")
    match = re.match(
        rf"^(?:please\s+)?(?:{_OPEN})\s+(?P<first>{SERVICE})\b"
        rf"|^(?P<second>{SERVICE})\s+(?:{_OPEN})(?=\s|[,.;]|$)",
        text, re.I,
    )
    if match:
        return {"full": platform_name(match["first"] or match["second"])}, text[match.end():].lstrip(" ,.;")
    return None


def parse_chat_pairs(text: str) -> dict[str, str]:
    """Parse separately addressed contacts in a dual-app instruction."""
    parts = re.split(rf"(?:,|\b(?:and|aur|then|और)\b)\s*(?=(?:{SERVICE})\b)",
                     text.strip(), flags=re.I)
    contacts = {}
    for part in parts:
        part = re.sub(r"^(?:and|then|aur|और)\s+", "", part.strip(" .!?।"), flags=re.I)
        match = re.fullmatch(
            rf"(?P<service>{SERVICE})\s+(?:(?:pe|par|on|पे|पर)\s+)?"
            r"(?P<recipient>.{1,80}?)\s+(?:se|ke\s+saath|से)"
            r"(?:\s+(?:(?:continuous\s+)?(?:chat|baat|बात))(?:\s+(?:start|handle|shuru|करो))?"
            r"(?:\s+(?:karo|करो))?)?", part, re.I)
        if match:
            recipient = match["recipient"].strip()
            if not re.search(r"[,;]|\b(?:and|aur)\b", recipient, re.I):
                contacts[platform_name(match["service"])] = recipient
    return contacts


class ChromeSocialWindows:
    """Own only the windows opened for this workspace."""

    def __init__(self):
        self._handles: dict[tuple[str, str], int] = {}
        self._lock = threading.Lock()

    def is_open(self, platform: str) -> bool:
        if not hasattr(ctypes, "windll"):
            return False
        return any(key[0] == platform and ctypes.windll.user32.IsWindow(wintypes.HWND(handle))
                   for key, handle in self._handles.copy().items())

    def show(self, browser: str, apps: dict[str, str], urls: dict[str, str] | None = None, *,
             browser_pids: dict[str, int] | None = None) -> dict[str, tuple]:
        if browser_pids is None and not Path(browser).is_file():
            raise RuntimeError("Google Chrome could not be found")
        user32 = ctypes.WinDLL("user32")
        dwm = ctypes.WinDLL("dwmapi")
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                       ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.IsWindow.argtypes = [wintypes.HWND]
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.MonitorFromWindow.restype = wintypes.HANDLE
        user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]
        user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]

        def chrome_handles(pid=None):
            handles = set()

            @callback_type
            def collect(handle, _):
                name = ctypes.create_unicode_buffer(64)
                if user32.IsWindowVisible(handle) and user32.GetClassNameW(handle, name, len(name)):
                    if name.value == "Chrome_WidgetWin_1":
                        owner = wintypes.DWORD()
                        user32.GetWindowThreadProcessId(handle, ctypes.byref(owner))
                        if pid is None or owner.value == pid:
                            handles.add(handle)
                return True

            user32.EnumWindows(collect, 0)
            return handles

        def visible_frame(handle):
            frame = wintypes.RECT()
            if dwm.DwmGetWindowAttribute(handle, 9, ctypes.byref(frame), ctypes.sizeof(frame)):
                user32.GetWindowRect(handle, ctypes.byref(frame))
            return frame

        class MonitorInfo(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("screen", wintypes.RECT),
                        ("work", wintypes.RECT), ("flags", wintypes.DWORD)]

        user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]

        def fullscreen(handle):
            info = MonitorInfo()
            info.size = ctypes.sizeof(info)
            if not user32.GetMonitorInfoW(user32.MonitorFromWindow(handle, 2), ctypes.byref(info)):
                raise RuntimeError("Chrome monitor bounds are unavailable")
            frame = visible_frame(handle)
            return tuple(getattr(frame, side) for side in ("left", "top", "right", "bottom")) == tuple(
                getattr(info.screen, side) for side in ("left", "top", "right", "bottom"))

        def set_fullscreen(handle, enabled):
            if fullscreen(handle) == enabled:
                return
            user32.ShowWindow(handle, 9)
            foreground = user32.GetForegroundWindow()
            current_thread = ctypes.windll.kernel32.GetCurrentThreadId()
            foreground_thread = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
            attached = (foreground_thread and foreground_thread != current_thread and
                        user32.AttachThreadInput(current_thread, foreground_thread, True))
            try:
                if not user32.SetForegroundWindow(handle):
                    # Alt releases Windows' foreground-lock restriction.
                    user32.keybd_event(0x12, 0, 0, 0)
                    user32.keybd_event(0x12, 0, 2, 0)
                    user32.SetForegroundWindow(handle)
            finally:
                if attached:
                    user32.AttachThreadInput(current_thread, foreground_thread, False)
            for _ in range(12):
                if user32.GetForegroundWindow() == handle:
                    break
                time.sleep(.05)
            else:
                raise RuntimeError("Chrome could not be focused for fullscreen")
            user32.keybd_event(0x7A, 0, 0, 0)
            user32.keybd_event(0x7A, 0, 2, 0)
            for _ in range(20):
                if fullscreen(handle) == enabled:
                    if not enabled:
                        time.sleep(.4)
                    return
                time.sleep(.05)
            raise RuntimeError("Chrome did not switch fullscreen mode")

        def place(handle, destination):
            x, y, width, height = destination
            hwnd = wintypes.HWND(handle)
            set_fullscreen(handle, False)
            user32.ShowWindow(hwnd, 9)
            for _ in range(5):
                raw = wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(raw))
                frame = visible_frame(hwnd)
                if not user32.SetWindowPos(hwnd, None, x + raw.left - frame.left, y + raw.top - frame.top,
                                           width + raw.right - frame.right + frame.left - raw.left,
                                           height + raw.bottom - frame.bottom + frame.top - raw.top, 0x0040):
                    raise RuntimeError("Chrome could not be positioned")
                time.sleep(.15)
                frame = visible_frame(hwnd)
                actual = (frame.left, frame.top, frame.right - frame.left, frame.bottom - frame.top)
                if all(abs(want - got) <= 2 for want, got in zip(destination, actual)):
                    return actual
            raise RuntimeError(f"Chrome window bounds {actual} did not match {destination}")

        def arrange():
            work = wintypes.RECT()
            if not user32.SystemParametersInfoW(48, 0, ctypes.byref(work), 0):
                raise RuntimeError("Windows screen area is unavailable")
            width, height = work.right - work.left, work.bottom - work.top
            half = width // 2
            positions = {
                "left": (work.left, work.top, half, height),
                "right": (work.left + half, work.top, width - half, height),
            }
            mode = "full" if "full" in apps else "split"
            visible = {(platform, mode) for platform in apps.values()}
            for key, handle in self._handles.items():
                if (key not in visible and (not browser_pids or key[0] not in browser_pids)
                        and user32.IsWindow(wintypes.HWND(handle))):
                    user32.ShowWindow(wintypes.HWND(handle), 6)
            results = {}
            for side, platform in apps.items():
                url = (urls or {}).get(platform) or URLS[platform]
                key = (platform, mode)
                handle = self._handles.get(key)
                if browser_pids:
                    pid = browser_pids[platform]
                    for _ in range(50):
                        candidates = chrome_handles(pid)
                        if candidates:
                            handle = max(candidates, key=lambda h: (
                                (frame := visible_frame(h)).right - frame.left) * (frame.bottom - frame.top))
                            self._handles.pop((platform, "split" if mode == "full" else "full"), None)
                            self._handles[key] = handle
                            break
                        time.sleep(.16)
                    else:
                        raise RuntimeError(f"{platform.title()} ka automation browser screen par nahi mila.")
                if not handle or not user32.IsWindow(wintypes.HWND(handle)):
                    before = chrome_handles()
                    subprocess.Popen([browser, "--new-window", url], stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
                    for _ in range(50):
                        candidates = chrome_handles() - before
                        if len(candidates) == 1:
                            (handle,) = candidates
                            self._handles[key] = handle
                            break
                        time.sleep(.16)
                    else:
                        raise RuntimeError(f"{platform.title()} did not open a Chrome window")
                if side == "full":
                    set_fullscreen(handle, True)
                    frame = visible_frame(wintypes.HWND(handle))
                    results[platform] = (frame.left, frame.top, frame.right - frame.left, frame.bottom - frame.top)
                else:
                    results[platform] = place(handle, positions[side])
            return results

        with self._lock:
            previous_dpi = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
            try:
                return arrange()
            finally:
                if previous_dpi:
                    user32.SetThreadDpiAwarenessContext(previous_dpi)
