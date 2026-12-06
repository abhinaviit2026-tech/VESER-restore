"""Low-level UI adapter for the installed WhatsApp Windows app.

Policy, intent routing, whitelisting, and user-facing replies remain in
``vesper.py``. This isolated process only operates exact accessible controls in
WhatsApp Desktop's current WebView2 window.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import time

# Keep Win32 rectangles and pyautogui coordinates in the same physical-pixel
# space on displays using 125%/150% scaling.
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

import win32con
import win32gui
from pywinauto import Desktop
from pywinauto.keyboard import send_keys


ROOT_CLASS = "WinUIDesktopWin32WindowClass"
WEBVIEW_CLASS = "Chrome_WidgetWin_1"


def _result(ok: bool, detail: str, **data) -> dict:
    return {"ok": ok, "detail": detail, **data}


def _top_windows() -> list[dict]:
    windows = []

    def collect(handle, output):
        title = win32gui.GetWindowText(handle)
        if "whatsapp" in title.casefold():
            output.append({
                "handle": handle,
                "title": title,
                "class": win32gui.GetClassName(handle),
                "visible": bool(win32gui.IsWindowVisible(handle)),
                "rect": win32gui.GetWindowRect(handle),
            })
        return True

    win32gui.EnumWindows(collect, windows)
    return windows


class WhatsAppWindows:
    def __init__(self):
        self.desktop = Desktop(backend="uia")

    def _roots(self) -> list[dict]:
        return [item for item in _top_windows()
                if item["class"] == ROOT_CLASS and item["visible"]]

    def _webviews(self):
        # WhatsApp 2.2627 exposes its WebView2 as a separate top-level native
        # window. Address it directly; a full UIA tree scan can crash on this build.
        return [self.desktop.window(handle=item["handle"])
                for item in _top_windows()
                if item["class"] == WEBVIEW_CLASS and item["visible"]]

    def open(self, timeout: float = 15.0):
        deadline = time.time() + timeout
        launched = False
        while time.time() < deadline:
            roots = self._roots()
            if roots:
                root = max(
                    roots,
                    key=lambda item: ((item["rect"][2] - item["rect"][0])
                                      * (item["rect"][3] - item["rect"][1])),
                )
                handle = root["handle"]
                try:
                    win32gui.ShowWindow(handle, win32con.SW_RESTORE)
                    flags = (win32con.SWP_NOMOVE | win32con.SWP_NOSIZE
                             | win32con.SWP_SHOWWINDOW)
                    # This reliably foregrounds the packaged WinUI app even when
                    # SetForegroundWindow is blocked by Windows focus rules.
                    win32gui.SetWindowPos(
                        handle, win32con.HWND_TOPMOST, 0, 0, 0, 0, flags)
                    win32gui.SetWindowPos(
                        handle, win32con.HWND_NOTOPMOST, 0, 0, 0, 0, flags)
                except Exception:
                    pass
                time.sleep(0.5)
                views = self._webviews()
                if views:
                    return max(
                        views,
                        key=lambda item: item.rectangle().width() * item.rectangle().height(),
                    )
            if not launched:
                launched = True
                os.startfile("whatsapp:")
            time.sleep(0.4)
        return None

    @staticmethod
    def _exact(root, title: str, control_type: str | None = None, timeout: float = 1.0):
        kwargs = {"title": title}
        if control_type:
            kwargs["control_type"] = control_type
        spec = root.child_window(**kwargs)
        return spec.wrapper_object() if spec.exists(timeout=timeout) else None

    @staticmethod
    def _click(control):
        try:
            control.invoke()
        except Exception:
            control.click_input()

    def open_chat(self, contact: str):
        webview = self.open()
        if not webview:
            return None, "Installed WhatsApp app did not open."
        try:
            search = webview.child_window(control_type="Edit", found_index=0)
            if not search.exists(timeout=3):
                return None, "Search or start a new chat control was not found."
            search.set_focus()
            send_keys("^a{BACKSPACE}")
            search.type_keys(contact, with_spaces=True, set_foreground=False)
            time.sleep(1.8)
            send_keys("{DOWN}{ENTER}")
        except Exception as exc:
            return None, f"WhatsApp contact search failed: {exc}"

        deadline = time.time() + 7.0
        while time.time() < deadline:
            header = self._exact(webview, contact, "Button", timeout=.25)
            if header:
                rect = header.rectangle()
                bounds = webview.rectangle()
                # Exact name plus right-pane header placement prevents a similar
                # search result from being treated as the selected contact.
                if (rect.left > bounds.left + bounds.width() * .35
                        and rect.top < bounds.top + 180):
                    return webview, ""
            time.sleep(.2)
        return None, f"Exact chat header '{contact}' was not verified."

    def call(self, contact: str, video: bool):
        webview, error = self.open_chat(contact)
        if not webview:
            return _result(False, error, stage="chat_verification")
        label = "Video call" if video else "Voice call"
        control = self._exact(webview, label, "Button", timeout=3)
        if not control:
            return _result(False, f"Native '{label}' control was not found.", stage="button")
        self._click(control)

        deadline = time.time() + 10.0
        while time.time() < deadline:
            for view in self._webviews():
                # "No answer" is also positive proof that the verified outgoing
                # call was placed; it is not a successful connection, but it is
                # a successfully executed call action.
                for state in ("Ringing", "Calling", "End call", "Cancel call", "No answer"):
                    if self._exact(view, state, timeout=.15):
                        return _result(
                            True,
                            f"WhatsApp {label.lower()} with {contact} is {state.lower()}.",
                            stage="confirmed", contact=contact, call_type=label, state=state,
                        )
            time.sleep(.25)
        return _result(
            False,
            f"'{label}' was clicked for verified {contact}, but call state was not confirmed.",
            stage="clicked_unconfirmed",
        )

    def accept(self, allowed: list[str]):
        accept_labels = (
            "Accept video call", "Accept voice call", "Accept call", "Answer call", "Accept",
        )
        self.open(timeout=4)
        for view in self._webviews():
            visible_callers = []
            for name in allowed:
                if (self._exact(view, name, "Text", timeout=.1)
                        or self._exact(view, name, "Button", timeout=.1)):
                    visible_callers.append(name)
            if len(visible_callers) != 1:
                continue
            for label in accept_labels:
                control = self._exact(view, label, "Button", timeout=.1)
                if control:
                    self._click(control)
                    return _result(True, f"Accepted WhatsApp call from {visible_callers[0]}.",
                                   contact=visible_callers[0])
        return _result(False, "No incoming call with one exact whitelisted caller was found.")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("open", "call", "accept"))
    parser.add_argument("--contact", default="")
    parser.add_argument("--video", action="store_true")
    parser.add_argument("--allowed-json", default="[]")
    args = parser.parse_args()
    try:
        adapter = WhatsAppWindows()
        if args.action == "open":
            result = _result(bool(adapter.open()), "Installed WhatsApp app opened.")
        elif args.action == "call":
            result = adapter.call(args.contact, args.video)
        else:
            result = adapter.accept(json.loads(args.allowed_json))
    except Exception as exc:
        result = _result(False, f"Native WhatsApp automation failed: {exc}", stage="exception")
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
