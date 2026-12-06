"""Windows UI Automation connector using ``pywinauto``.

Provides reliable, deterministic control over Windows desktop applications:
clicking buttons, typing text, finding UI elements, managing windows, and
capturing screenshots.  This is the bridge between VESPER's voice/text commands
and the Windows accessibility tree.

Falls back gracefully on non-Windows platforms or when pywinauto is missing.
"""

from __future__ import annotations

import logging
import os
import platform
import time
from pathlib import Path
from typing import Any

from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec

log = logging.getLogger("vesper_os.connectors.windows_agent")

_IS_WINDOWS = platform.system() == "Windows"
_PYWINAUTO_AVAILABLE = False

if _IS_WINDOWS:
    try:
        import pywinauto  # type: ignore[import-untyped]
        from pywinauto import Desktop as PwaDesktop  # type: ignore[import-untyped]
        _PYWINAUTO_AVAILABLE = True
    except ImportError:
        pywinauto = None  # type: ignore[assignment]
        PwaDesktop = None  # type: ignore[misc,assignment]


class WindowsAgentConnector(Connector):
    name = "windows_agent"

    def on_load(self) -> None:
        self._desktop = None
        if _PYWINAUTO_AVAILABLE:
            try:
                self._desktop = PwaDesktop(backend="uia")
            except Exception as e:  # noqa: BLE001
                log.warning("Could not initialize pywinauto Desktop: %s", e)

    def health_check(self):
        if not _IS_WINDOWS:
            return False, "Windows-only connector (current OS: {})".format(platform.system())
        if not _PYWINAUTO_AVAILABLE:
            return False, "pywinauto not installed (pip install pywinauto)"
        return True, "pywinauto UIA backend ready"

    def tools(self):
        return self.bind_tools([
            ToolSpec(
                name="windows_agent.list_windows",
                description="List all currently open/visible windows on the desktop.",
                params=[],
                returns="value=list of window titles",
                examples=[
                    "list all open windows", "kaunsi windows khuli hain",
                    "show me open apps", "desktop pe kya kya chalu hai",
                ],
                side_effects=False,
                handler=self._list_windows,
            ),
            ToolSpec(
                name="windows_agent.focus_window",
                description="Bring a window to the foreground by its title (partial match).",
                params=[
                    ToolParam("title", "string", "Window title or partial match", required=True),
                ],
                returns="value=focused window title",
                examples=[
                    "focus on Chrome", "Notepad ko aage lao",
                    "bring VS Code to front", "switch to Discord",
                ],
                handler=self._focus_window,
            ),
            ToolSpec(
                name="windows_agent.click",
                description="Click a UI element in the focused window by its name, text, or automation ID.",
                params=[
                    ToolParam("target", "string",
                              "Button/element name, text, or automation ID to click",
                              required=True),
                    ToolParam("window_title", "string",
                              "Window to target (optional — uses foreground window)"),
                    ToolParam("double_click", "boolean", "Double-click instead of single", default=False),
                ],
                returns="value=confirmation of click",
                examples=[
                    "click the Save button", "Save button pe click karo",
                    "click OK in the dialog", "Submit pe click kar do",
                ],
                handler=self._click,
            ),
            ToolSpec(
                name="windows_agent.type_text",
                description="Type text into the currently focused element or a named text field.",
                params=[
                    ToolParam("text", "string", "Text to type", required=True),
                    ToolParam("target", "string",
                              "Name of the text field (optional — types into focused element)"),
                    ToolParam("window_title", "string", "Window to target (optional)"),
                    ToolParam("clear_first", "boolean", "Clear existing text first", default=False),
                ],
                returns="value=confirmation",
                examples=[
                    "type 'Hello World' in the search box",
                    "search box mein 'AI news' likh do",
                    "type my password in the login field",
                ],
                handler=self._type_text,
            ),
            ToolSpec(
                name="windows_agent.find_element",
                description="Find a UI element in a window and return its properties.",
                params=[
                    ToolParam("name", "string",
                              "Element name, text, or automation ID to find",
                              required=True),
                    ToolParam("window_title", "string", "Window to search in (optional)"),
                ],
                returns="value=element properties (name, type, enabled, visible, rect)",
                side_effects=False,
                examples=[
                    "find the Submit button", "search box kahan hai",
                    "is there a login button on screen",
                ],
                handler=self._find_element,
            ),
            ToolSpec(
                name="windows_agent.screenshot",
                description="Capture a screenshot of a specific window or the entire screen.",
                params=[
                    ToolParam("window_title", "string",
                              "Window to capture (optional — captures full screen)"),
                    ToolParam("save_path", "string",
                              "File path to save screenshot (optional — auto-generated)"),
                ],
                returns="value=screenshot file path",
                side_effects=False,
                examples=[
                    "take a screenshot", "screen ka screenshot le lo",
                    "capture the Chrome window", "Notepad ka screenshot",
                ],
                handler=self._screenshot,
            ),
        ])

    # ── handlers ──────────────────────────────────────────────────────────────

    def _list_windows(self) -> ToolResult:
        if not _PYWINAUTO_AVAILABLE:
            return ToolResult.fail("pywinauto not available")
        try:
            from pywinauto import Desktop as D  # type: ignore[import-untyped]
            desktop = D(backend="uia")
            windows = desktop.windows()
            titles = [w.window_text() for w in windows if w.window_text().strip()]
            return ToolResult.success(
                value=titles,
                summary=f"{len(titles)} windows open: {', '.join(titles[:5])}{'...' if len(titles) > 5 else ''}",
            )
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"Failed to list windows: {e}")

    def _focus_window(self, title: str) -> ToolResult:
        if not _PYWINAUTO_AVAILABLE:
            return ToolResult.fail("pywinauto not available")
        try:
            from pywinauto import Desktop as D  # type: ignore[import-untyped]
            desktop = D(backend="uia")
            windows = desktop.windows()
            target = None
            title_lower = title.lower()
            for w in windows:
                wt = w.window_text()
                if title_lower in wt.lower():
                    target = w
                    break
            if not target:
                return ToolResult.fail(f"Window with title containing '{title}' not found")
            target.set_focus()
            time.sleep(0.3)
            return ToolResult.success(
                value=target.window_text(),
                summary=f"Focused: {target.window_text()}",
            )
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"Failed to focus window: {e}")

    def _click(self, target: str, window_title: str = "",
               double_click: bool = False) -> ToolResult:
        if not _PYWINAUTO_AVAILABLE:
            return ToolResult.fail("pywinauto not available")
        try:
            from pywinauto import Desktop as D  # type: ignore[import-untyped]
            app_window = self._get_window(window_title)
            if not app_window:
                return ToolResult.fail(
                    f"Could not find window{' ' + window_title if window_title else ''}")

            # Try multiple strategies to find the element
            element = None
            for method in ["name", "title", "auto_id", "best_match"]:
                try:
                    if method == "name":
                        element = app_window.child_window(title=target)
                    elif method == "title":
                        element = app_window.child_window(title_re=f".*{target}.*")
                    elif method == "auto_id":
                        element = app_window.child_window(auto_id=target)
                    else:
                        element = app_window.child_window(best_match=target)
                    if element.exists():
                        break
                    element = None
                except Exception:  # noqa: BLE001
                    element = None

            if not element or not element.exists():
                return ToolResult.fail(f"Element '{target}' not found in the window")

            if double_click:
                element.double_click_input()
            else:
                element.click_input()
            time.sleep(0.2)
            return ToolResult.success(
                value=f"{'Double-clicked' if double_click else 'Clicked'} '{target}'",
                summary=f"{'Double-clicked' if double_click else 'Clicked'} '{target}' successfully",
            )
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"Click failed: {e}")

    def _type_text(self, text: str, target: str = "", window_title: str = "",
                   clear_first: bool = False) -> ToolResult:
        if not _PYWINAUTO_AVAILABLE:
            return ToolResult.fail("pywinauto not available")
        try:
            app_window = self._get_window(window_title)
            if not app_window:
                return ToolResult.fail("Could not find target window")

            if target:
                element = None
                try:
                    element = app_window.child_window(title_re=f".*{target}.*", control_type="Edit")
                    if not element.exists():
                        element = app_window.child_window(best_match=target)
                except Exception:  # noqa: BLE001
                    element = app_window.child_window(best_match=target)

                if element and element.exists():
                    element.click_input()
                    time.sleep(0.1)
                    if clear_first:
                        element.type_keys("^a{DELETE}", with_spaces=True)
                    element.type_keys(text, with_spaces=True, with_newlines=True)
                else:
                    return ToolResult.fail(f"Text field '{target}' not found")
            else:
                # Type into whatever is focused
                import pywinauto.keyboard as kbd  # type: ignore[import-untyped]
                if clear_first:
                    kbd.send_keys("^a{DELETE}")
                kbd.send_keys(text, with_spaces=True, with_newlines=True)

            return ToolResult.success(
                value=f"Typed '{text[:50]}{'...' if len(text) > 50 else ''}'"
                      + (f" into '{target}'" if target else ""),
                summary=f"Text typed successfully",
            )
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"Type failed: {e}")

    def _find_element(self, name: str, window_title: str = "") -> ToolResult:
        if not _PYWINAUTO_AVAILABLE:
            return ToolResult.fail("pywinauto not available")
        try:
            app_window = self._get_window(window_title)
            if not app_window:
                return ToolResult.fail("Could not find target window")

            element = None
            for method in [
                lambda: app_window.child_window(title=name),
                lambda: app_window.child_window(title_re=f".*{name}.*"),
                lambda: app_window.child_window(best_match=name),
            ]:
                try:
                    el = method()
                    if el.exists():
                        element = el
                        break
                except Exception:  # noqa: BLE001
                    continue

            if not element or not element.exists():
                return ToolResult.fail(f"Element '{name}' not found")

            info = {
                "name": element.window_text(),
                "control_type": element.element_info.control_type,
                "enabled": element.is_enabled(),
                "visible": element.is_visible(),
                "rectangle": str(element.rectangle()),
            }
            return ToolResult.success(
                value=info,
                summary=f"Found '{info['name']}' ({info['control_type']})",
            )
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"Element search failed: {e}")

    def _screenshot(self, window_title: str = "", save_path: str = "") -> ToolResult:
        if not _PYWINAUTO_AVAILABLE:
            return ToolResult.fail("pywinauto not available")
        try:
            if not save_path:
                ts = time.strftime("%Y%m%d_%H%M%S")
                save_path = str(Path(os.environ.get("USERPROFILE", ".")) / "Desktop" / f"vesper_screenshot_{ts}.png")

            if window_title:
                app_window = self._get_window(window_title)
                if app_window:
                    img = app_window.capture_as_image()
                else:
                    return ToolResult.fail(f"Window '{window_title}' not found")
            else:
                # Full screen capture
                from pywinauto import Desktop as D  # type: ignore[import-untyped]
                desktop = D(backend="uia")
                img = desktop.windows()[0].capture_as_image() if desktop.windows() else None
                if img is None:
                    return ToolResult.fail("No windows to capture")

            Path(save_path).parent.mkdir(parents=True, exist_ok=True)
            img.save(save_path)
            return ToolResult.success(
                value=save_path,
                summary=f"Screenshot saved to {save_path}",
                path=save_path,
            )
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"Screenshot failed: {e}")

    # ── helpers ───────────────────────────────────────────────────────────────

    def _get_window(self, title: str = ""):
        """Get a pywinauto window wrapper by title (partial match) or the foreground window."""
        try:
            from pywinauto import Desktop as D  # type: ignore[import-untyped]
            desktop = D(backend="uia")
            if title:
                for w in desktop.windows():
                    if title.lower() in w.window_text().lower():
                        return w
                return None
            # Return the foreground/active window
            windows = desktop.windows()
            return windows[0] if windows else None
        except Exception:  # noqa: BLE001
            return None
