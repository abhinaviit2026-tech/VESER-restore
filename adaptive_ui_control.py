"""Adaptive desktop missions and truly hidden background media for Vesper."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from websocket import create_connection


class AdaptiveUIController:
    """Turns vague app/game complaints into researched, vision-driven missions."""

    ISSUE_RE = re.compile(
        r"\b(game|fps|lag|lagging|glitch|stutter|frame drop|hang|freeze)\b", re.I
    )
    CONFIRM_RE = re.compile(
        r"^\s*(yes|yeah|yep|haan|ha|kar(?:o|de)|fix(?: it)?|optimi[sz]e|chalu kar)\b", re.I
    )

    def __init__(self) -> None:
        self._pending: dict | None = None
        self._lock = threading.RLock()

    def maybe_handle(self, text: str) -> str | None:
        clean = (text or "").strip()
        with self._lock:
            if self._pending and self.CONFIRM_RE.search(clean):
                pending = self._pending
                self._pending = None
                return self._game_mission(pending)
            if self.ISSUE_RE.search(clean) and re.search(
                r"\b(glitch|lag|stutter|fps|frame|hang|freeze|slow|problem)\b", clean, re.I
            ):
                active = self._active_window()
                self._pending = {"request": clean, "active_window": active}
                return (
                    f"Mujhe current window '{active}' dikh rahi hai. Main PC specs check karke, "
                    "is game ki optimized graphics settings research karke, Gemini Live vision se "
                    "Settings ke buttons locate aur safe changes apply kar sakta hoon. Fix karu?"
                )
        return None

    def _game_mission(self, pending: dict) -> str:
        specs = self._gaming_specs()
        active = pending.get("active_window") or self._active_window()
        query = (
            f"{active} best optimized graphics settings {specs.get('gpu','')} "
            f"{specs.get('resolution','')} stable FPS"
        )
        research = self._search_snippets(query)
        return (
            "VISION_MISSION: The user explicitly confirmed a game optimization. "
            f"Current/previous game window: {active}. Hardware: {json.dumps(specs)}. "
            f"Fresh settings research snippets: {research or 'No reliable snippets returned; use conservative defaults.'} "
            "Use the latest Gemini Live screen frames and the visual UI tools. Return to/focus the game, "
            "open its Settings/Options, find Display or Graphics, and apply conservative stable-FPS settings "
            "appropriate for this hardware. Prefer fullscreen, native resolution, an FPS cap matching the display, "
            "DLSS/FSR Quality or Balanced when available, medium shadows/effects, low motion blur, and textures that "
            "fit VRAM. Never click purchase, account, delete-save, uninstall, or reset-progress controls. "
            "Do not change resolution blindly if the current value is unreadable. After Apply, report exactly what changed; "
            "if the game requires restart or a risky confirmation, ask first."
        )

    @staticmethod
    def _active_window() -> str:
        if os.name == "nt":
            script = (
                "Add-Type -AssemblyName System.Windows.Forms;"
                "$sig='[DllImport(\"user32.dll\")]public static extern IntPtr GetForegroundWindow();"
                "[DllImport(\"user32.dll\",CharSet=CharSet.Unicode)]public static extern int "
                "GetWindowText(IntPtr h,System.Text.StringBuilder s,int n);';"
                "Add-Type -MemberDefinition $sig -Name Win -Namespace V;"
                "$h=[V.Win]::GetForegroundWindow();$s=New-Object Text.StringBuilder 512;"
                "[void][V.Win]::GetWindowText($h,$s,512);$s.ToString()"
            )
            try:
                return subprocess.run(
                    ["powershell", "-NoProfile", "-Command", script],
                    capture_output=True, text=True, timeout=4,
                    encoding="utf-8", errors="replace",
                ).stdout.strip() or "current game"
            except Exception:
                pass
        return "current game"

    @staticmethod
    def _gaming_specs() -> dict:
        specs = {"gpu": "unknown GPU", "vram_mb": 0, "ram_gb": 0, "resolution": ""}
        try:
            import psutil
            specs["ram_gb"] = round(psutil.virtual_memory().total / (1024 ** 3), 1)
        except Exception:
            pass
        try:
            raw = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=4,
                encoding="utf-8", errors="replace",
            ).stdout.strip().splitlines()
            if raw:
                gpu, memory = [part.strip() for part in raw[0].rsplit(",", 1)]
                specs.update(gpu=gpu, vram_mb=int(float(memory)))
        except Exception:
            pass
        try:
            import pyautogui
            size = pyautogui.size()
            specs["resolution"] = f"{size.width}x{size.height}"
        except Exception:
            pass
        return specs

    @staticmethod
    def _search_snippets(query: str) -> str:
        try:
            url = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query})
            request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 Vesper/1.0"})
            with urllib.request.urlopen(request, timeout=10) as response:
                html = response.read(1_500_000).decode("utf-8", errors="replace")
            snippets = re.findall(
                r'class="result__snippet"[^>]*>(.*?)</(?:a|div)>', html, re.I | re.S
            )
            clean = []
            for item in snippets[:4]:
                text = re.sub(r"<[^>]+>", " ", item)
                text = re.sub(r"\s+", " ", text).strip()
                if text:
                    clean.append(text)
            return " | ".join(clean)[:1800]
        except Exception:
            return ""


class HiddenBackgroundPlayer:
    """Play a resolved YouTube video in an off-screen, dedicated Chrome app."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.profile = self.root / "runtime" / "background_music_profile"
        self.debug_port = 9223
        self._process: subprocess.Popen | None = None
        self._lock = threading.RLock()
        self._ready_event = threading.Event()
        self._last_status = "stopped"
        self._last_title = ""

    def _download_audio(self, query: str) -> tuple[Path, str]:
        import imageio_ffmpeg
        from yt_dlp import YoutubeDL

        cache = self.root / "runtime" / "music_cache"
        cache.mkdir(parents=True, exist_ok=True)
        options = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "format": "bestaudio",
            "outtmpl": str(cache / "%(id)s.%(ext)s"),
            "ffmpeg_location": imageio_ffmpeg.get_ffmpeg_exe(),
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }],
        }
        with YoutubeDL(options) as downloader:
            info = downloader.extract_info(
                f"ytsearch1:{query} official full song T-Series", download=True
            )
            entry = (info.get("entries") or [info])[0]
            path = cache / f"{entry.get('id')}.mp3"
            if not path.is_file():
                matches = list(cache.glob(f"{entry.get('id')}.*"))
                if not matches:
                    raise RuntimeError("Downloaded audio file nahi mila")
                path = matches[0]
            return path, entry.get("title") or query

    @staticmethod
    def _chrome() -> str | None:
        candidates = [
            shutil.which("chrome"),
            os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
        ]
        return next((value for value in candidates if value and Path(value).is_file()), None)

    @staticmethod
    def _resolve_video(query: str) -> tuple[str, str]:
        clean_query = re.sub(
            r"\b(?:song|gana|gaana|play|baja(?:o|do)?|chala(?:o|do)?)\b",
            " ",
            query,
            flags=re.I,
        )
        clean_query = re.sub(r"\s+", " ", clean_query).strip() or query.strip()
        search = "https://www.youtube.com/results?" + urllib.parse.urlencode(
            {"search_query": f"{clean_query} official song audio"}
        )
        request = urllib.request.Request(search, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=12) as response:
            html = response.read(3_000_000).decode("utf-8", errors="replace")
        candidates: list[tuple[int, str, str]] = []
        wanted = set(re.findall(r"[a-z0-9]+", clean_query.lower()))
        for block in re.findall(r'"videoRenderer":\{(.{0,18000}?)\}\}\}', html, re.S):
            video_match = re.search(r'"videoId":"([\w-]{11})"', block)
            title_match = re.search(
                r'"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)+)"', block
            )
            if not video_match or not title_match:
                continue
            raw_title = title_match.group(1)
            try:
                title = json.loads(f'"{raw_title}"')
            except Exception:
                title = raw_title
            title_words = set(re.findall(r"[a-z0-9]+", title.lower()))
            score = len(wanted & title_words) * 10
            if wanted and wanted.issubset(title_words):
                score += 50
            if re.search(r"\b(official|audio|lyrics?|full song)\b", title, re.I):
                score += 5
            if re.search(r"\b(shorts?|reaction|cover|remix)\b", title, re.I):
                score -= 8
            candidates.append((score, video_match.group(1), title))
        if not candidates:
            ids = list(dict.fromkeys(re.findall(r'"videoId":"([\w-]{11})"', html)))
            if not ids:
                raise RuntimeError("YouTube par matching playable video nahi mila")
            return (
                f"https://www.youtube.com/watch?v={ids[0]}&autoplay=1",
                clean_query,
            )
        _, video_id, title = max(candidates, key=lambda item: item[0])
        if not video_id:
            raise RuntimeError("YouTube par matching playable video nahi mila")
        return (
            f"https://www.youtube.com/watch?v={video_id}&autoplay=1",
            title,
        )

    def play(self, query: str) -> str:
        clean = (query or "").strip()
        if not clean:
            return "Kaunsa song play karna hai?"
        chrome = self._chrome()
        if not chrome:
            return "Background player ke liye Google Chrome nahi mila."
        try:
            url, title = self._resolve_video(clean)
        except Exception as exc:
            return f"Exact song resolve nahi hua: {exc}"
        foreground = self._foreground_window()
        with self._lock:
            self.stop()
            self._ready_event.clear()
            self.profile.mkdir(parents=True, exist_ok=True)
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self._process = subprocess.Popen(
                [
                    chrome,
                    f"--user-data-dir={self.profile}",
                    f"--remote-debugging-port={self.debug_port}",
                    "--remote-allow-origins=*",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-session-crashed-bubble",
                    "--disable-background-media-suspend",
                    "--disable-background-timer-throttling",
                    "--disable-renderer-backgrounding",
                    "--disable-backgrounding-occluded-windows",
                    "--disable-features=CalculateNativeWinOcclusion",
                    "--autoplay-policy=no-user-gesture-required",
                    "--window-position=-32000,-32000",
                    "--window-size=480,270",
                    f"--app={url}",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
            self._last_status = "starting"
            self._last_title = title
            process = self._process
        threading.Thread(
            target=self._prepare_hidden_playback,
            args=(process, foreground),
            daemon=True,
            name="vesper-hidden-music",
        ).start()
        if not self._ready_event.wait(timeout=12):
            return (f"Background player ne '{title}' khola, but playback verification "
                    "timeout ho gaya.")
        status = self.status().get("status")
        if status == "playing":
            return (f"Background mein confirmed playing: '{title}' — browser screen "
                    "par nahi aayega.")
        return f"Background playback failed/unconfirmed for '{title}'."

    def _prepare_hidden_playback(self, process: subprocess.Popen, foreground: int) -> None:
        time.sleep(0.35)
        # The app window is already positioned far off-screen. Let YouTube load
        # and begin media before applying SW_HIDE; hiding too early makes Chrome
        # defer the video network pipeline (readyState remains zero).
        playing = self._force_playback()
        self._hide_process_windows(process.pid)
        with self._lock:
            if self._process is process and process.poll() is None:
                self._last_status = "playing" if playing else "playback_unconfirmed"
        self._ready_event.set()
        if foreground:
            self._restore_focus(foreground)

    def _force_playback(self) -> bool:
        """Explicitly play and unmute because URL autoplay is often ignored."""
        endpoint = f"http://127.0.0.1:{self.debug_port}/json"
        for _ in range(20):
            time.sleep(.35)
            try:
                with urllib.request.urlopen(endpoint, timeout=2) as response:
                    pages = json.loads(response.read().decode("utf-8", errors="replace"))
                page = next(
                    (item for item in pages if "youtube.com" in item.get("url", "")),
                    None,
                )
                if not page or not page.get("webSocketDebuggerUrl"):
                    continue
                ws = create_connection(page["webSocketDebuggerUrl"], timeout=3)
                try:
                    ws.send(json.dumps({
                        "id": 1,
                        "method": "Runtime.evaluate",
                        "params": {
                            "expression": """
                                (async () => {
                                  const v = document.querySelector('video');
                                  if (!v) return 'waiting';
                                  v.muted = false;
                                  v.volume = 1;
                                  await v.play();
                                  await new Promise(resolve => setTimeout(resolve, 700));
                                  return {currentTime: v.currentTime, paused: v.paused,
                                          readyState: v.readyState, volume: v.volume};
                                })()
                            """,
                            "awaitPromise": True,
                            "returnByValue": True,
                        },
                    }))
                    message = json.loads(ws.recv())
                finally:
                    ws.close()
                value = (((message.get("result") or {}).get("result") or {}).get("value"))
                if (isinstance(value, dict) and not value.get("paused", True)
                        and int(value.get("readyState", 0)) >= 2):
                    return True
            except Exception:
                continue
        return False

    @staticmethod
    def _hide_process_windows(root_pid: int) -> None:
        """Hide all top-level windows belonging to the music Chrome process tree."""
        if os.name != "nt" or not root_pid:
            return
        pids = {int(root_pid)}
        try:
            import psutil
            pids.update(child.pid for child in psutil.Process(root_pid).children(recursive=True))
        except Exception:
            pass
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

            def hide(hwnd, _lparam):
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if int(pid.value) in pids and user32.IsWindowVisible(hwnd):
                    user32.ShowWindow(hwnd, 0)
                return True

            user32.EnumWindows(callback_type(hide), 0)
        except Exception:
            pass

    def status(self) -> dict:
        with self._lock:
            return {
                "status": self._last_status,
                "title": self._last_title,
                "pid": self._process.pid if self._process else None,
            }

    def stop(self) -> str:
        with self._lock:
            process = self._process
            self._process = None
        if not process or process.poll() is not None:
            self._last_status = "stopped"
            return "Background music already off hai."
        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8,
                )
            else:
                process.terminate()
        except Exception:
            pass
        self._last_status = "stopped"
        return "Background music stop kar di."

    @staticmethod
    def _foreground_window() -> int:
        if os.name != "nt":
            return 0
        try:
            import ctypes
            return int(ctypes.windll.user32.GetForegroundWindow())
        except Exception:
            return 0

    @staticmethod
    def _restore_focus(hwnd: int) -> None:
        """Chrome may briefly activate its off-screen app; give focus back."""
        if os.name != "nt" or not hwnd:
            return
        try:
            import ctypes
            user32 = ctypes.windll.user32
            for delay in (.25, .7, 1.5, 2.5):
                time.sleep(delay)
                if user32.IsWindow(hwnd):
                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                    user32.SetForegroundWindow(hwnd)
        except Exception:
            pass
