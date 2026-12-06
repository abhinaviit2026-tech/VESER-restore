"""Deterministic Windows app, website, URL, file, and folder launcher.

This module deliberately does not depend on an LLM.  Simple "open ..." commands
must continue to work when Gemini is offline, rate-limited, or still loading.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
import webbrowser
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable


WEBSITE_ALIASES = {
    "google": "https://www.google.com",
    "youtube": "https://www.youtube.com",
    "gmail": "https://mail.google.com",
    "google drive": "https://drive.google.com",
    "drive": "https://drive.google.com",
    "google maps": "https://maps.google.com",
    "maps": "https://maps.google.com",
    "github": "https://github.com",
    "chatgpt": "https://chatgpt.com",
    "chat gpt": "https://chatgpt.com",
    "gemini": "https://gemini.google.com",
    "claude": "https://claude.ai",
    "whatsapp web": "https://web.whatsapp.com",
    "instagram": "https://www.instagram.com",
    "facebook": "https://www.facebook.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "linkedin": "https://www.linkedin.com",
    "netflix": "https://www.netflix.com",
    "spotify web": "https://open.spotify.com",
    "tradingview": "https://www.tradingview.com",
}


APP_EXECUTABLES = {
    "chrome": ("chrome.exe",),
    "google chrome": ("chrome.exe",),
    "edge": ("msedge.exe",),
    "microsoft edge": ("msedge.exe",),
    "firefox": ("firefox.exe",),
    "notepad": ("notepad.exe",),
    "calculator": ("calc.exe",),
    "calc": ("calc.exe",),
    "paint": ("mspaint.exe",),
    "file explorer": ("explorer.exe",),
    "file manager": ("explorer.exe",),
    "explorer": ("explorer.exe",),
    "control panel": ("control.exe",),
    "windows control panel": ("control.exe",),
    "task manager": ("taskmgr.exe",),
    "command prompt": ("cmd.exe",),
    "cmd": ("cmd.exe",),
    "powershell": ("powershell.exe",),
    "terminal": ("wt.exe",),
    "windows terminal": ("wt.exe",),
    "snipping tool": ("snippingtool.exe",),
    "word": ("winword.exe",),
    "microsoft word": ("winword.exe",),
    "excel": ("excel.exe",),
    "powerpoint": ("powerpnt.exe",),
    "outlook": ("outlook.exe",),
    "teams": ("ms-teams.exe", "teams.exe"),
    "vlc": ("vlc.exe",),
    "visual studio code": ("code.exe", "code"),
    "vs code": ("code.exe", "code"),
    "vscode": ("code.exe", "code"),
    "steam": ("steam.exe",),
    "ubisoft connect": ("upc.exe",),
}


APP_PROTOCOLS = {
    "settings": "ms-settings:",
    "spotify": "spotify:",
    "whatsapp": "whatsapp:",
    "telegram": "tg:",
    "zoom": "zoommtg:",
    "camera": "microsoft.windows.camera:",
    "clock": "ms-clock:",
    "photos": "ms-photos:",
    "microsoft store": "ms-windows-store:",
}

FOLDER_ALIASES = {
    "home": "",
    "home folder": "",
    "user folder": "",
    "desktop": "Desktop",
    "desktop folder": "Desktop",
    "downloads": "Downloads",
    "downloads folder": "Downloads",
    "documents": "Documents",
    "documents folder": "Documents",
    "pictures": "Pictures",
    "pictures folder": "Pictures",
    "music folder": "Music",
    "videos": "Videos",
    "videos folder": "Videos",
}


INSTALL_HINTS = {
    "chrome.exe": (
        r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
        r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
        r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
    ),
    "msedge.exe": (
        r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
        r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
    ),
    "firefox.exe": (
        r"%ProgramFiles%\Mozilla Firefox\firefox.exe",
        r"%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe",
    ),
    "code.exe": (
        r"%LocalAppData%\Programs\Microsoft VS Code\Code.exe",
        r"%ProgramFiles%\Microsoft VS Code\Code.exe",
    ),
    "vlc.exe": (
        r"%ProgramFiles%\VideoLAN\VLC\vlc.exe",
        r"%ProgramFiles(x86)%\VideoLAN\VLC\vlc.exe",
    ),
    "steam.exe": (r"%ProgramFiles(x86)%\Steam\steam.exe",),
    "upc.exe": (
        r"%ProgramFiles(x86)%\Ubisoft\Ubisoft Game Launcher\upc.exe",
        r"%ProgramFiles%\Ubisoft\Ubisoft Game Launcher\upc.exe",
    ),
}


@dataclass(slots=True)
class OpenRequest:
    target: str
    preferred_kind: str = "auto"


@dataclass(slots=True)
class LaunchResult:
    ok: bool
    kind: str
    target: str
    resolved: str = ""
    message: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(slots=True)
class GameEntry:
    name: str
    launch: str
    install_dir: str
    source: str = "disk"
    modified: float = 0.0
    protocol: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


class GameCatalog:
    """Fast persistent index for launcher-managed and unpacked PC games.

    The expensive disk walk runs in the background and only visits likely game
    roots. Voice commands resolve against the in-memory/cache snapshot, so
    opening a game never waits for a whole-drive search.
    """

    _GENERIC_DIRS = {
        "games", "game", "content", "binaries", "binary", "bin", "win64",
        "win32", "x64", "x86", "release", "shipping", "launcher", "client",
    }
    _SKIP_ROOTS = {
        "$recycle.bin", "$sysreset", "documents and settings", "program files",
        "program files (x86)", "programdata", "recovery", "system volume information",
        "users", "windows", "perflogs", "inetpub", "onedrivetemp",
    }
    _SKIP_DIR_PARTS = {
        "_commonredist", "_redist", "redist", "redistributables", "support",
        "installer", "installers", "directx", "dotnet", "vcredist", "crashreporter",
    }
    _TECH_DIR = re.compile(
        r"^(?:_?windows\s*\d*\s*fix|fix(?:es)?|patch(?:es)?|mods?|tools?|sdk|"
        r"engine|plugins?|drivers?|support|content|binaries|bin|"
        r"win[\s_-]*x?(?:32|64)|x(?:86|64))$",
        re.I,
    )
    _AUXILIARY_GAME_DIR = re.compile(
        r"^_?(?:update(?:\s+to)?|patch(?:es)?|hotfix)(?:\b|[\s_.-])",
        re.I,
    )
    _BAD_EXE = re.compile(
        r"(?:unins|uninstall|setup|install|crash|report|redist|dxsetup|vcredist|"
        r"easyanticheat|unitycrash|benchmark|updater|update|helper|service|"
        r"quick(?:sfv)?|oalinst|prereq|repair|register|cleanup)", re.I,
    )

    def __init__(
        self,
        cache_path: Path,
        *,
        roots: list[Path] | None = None,
        startfile: Callable[[str], object] | None = None,
        popen: Callable[..., subprocess.Popen] | None = None,
        shell_execute: Callable[..., int] | None = None,
        platform_name: str | None = None,
        environ: dict[str, str] | None = None,
    ) -> None:
        self.cache_path = Path(cache_path)
        self._explicit_roots = [Path(p) for p in roots] if roots is not None else None
        self._startfile = startfile if startfile is not None else getattr(os, "startfile", None)
        self._popen = popen or subprocess.Popen
        self._shell_execute = shell_execute
        self._platform = platform_name or os.name
        self._environ = environ or os.environ
        self._lock = threading.RLock()
        self._entries: list[GameEntry] = []
        self._refreshing = False
        self._load_cache()

    @staticmethod
    def _key(value: str) -> str:
        value = re.sub(r"(?i)\b(?:game|edition|remastered|complete|definitive)\b", " ", value)
        value = re.sub(r"(?i)(?:steamrip(?:\.com)?|fitgirl|repack)", " ", value)
        return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()

    @staticmethod
    def _display_name(value: str) -> str:
        value = re.sub(r"(?i)(?:[-_. ]*steamrip(?:\.com)?|[-_. ]*fitgirl|[-_. ]*repack)", "", value)
        value = re.sub(r"[_\.]+", " ", value)
        return re.sub(r"\s+", " ", value).strip(" -_")

    def _load_cache(self) -> None:
        try:
            payload = json.loads(self.cache_path.read_text(encoding="utf-8"))
            rows = payload.get("games", []) if isinstance(payload, dict) else []
            entries = [GameEntry(**row) for row in rows if isinstance(row, dict)]
            self._entries = [entry for entry in entries if entry.protocol or Path(entry.launch).is_file()]
        except Exception:
            self._entries = []

    def _save_cache(self, entries: list[GameEntry]) -> None:
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "updated_at": time.time(),
                "games": [entry.to_dict() for entry in entries],
            }
            temp = self.cache_path.with_suffix(self.cache_path.suffix + ".tmp")
            temp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            temp.replace(self.cache_path)
        except OSError:
            pass

    def _fixed_drives(self) -> list[Path]:
        if self._explicit_roots is not None:
            return []
        drives: list[Path] = []
        if self._platform == "nt":
            try:
                import ctypes
                mask = ctypes.windll.kernel32.GetLogicalDrives()
                for index in range(26):
                    if mask & (1 << index):
                        root = f"{chr(65 + index)}:\\"
                        if ctypes.windll.kernel32.GetDriveTypeW(root) == 3:
                            drives.append(Path(root))
            except Exception:
                pass
        if not drives:
            drives.append(Path(self._environ.get("SystemDrive", "C:") + "\\"))
        return drives

    def _scan_roots(self) -> list[Path]:
        if self._explicit_roots is not None:
            return [root for root in self._explicit_roots if root.is_dir()]
        roots: list[Path] = []
        for drive in self._fixed_drives():
            for name in ("Games", "Game", "XboxGames", "SteamLibrary"):
                candidate = drive / name
                if candidate.is_dir():
                    roots.append(candidate)
            try:
                for child in drive.iterdir():
                    if (child.is_dir() and child.name.lower() not in self._SKIP_ROOTS
                            and child not in roots and self._looks_like_game_root(child)):
                        roots.append(child)
            except OSError:
                continue
        return roots

    def _looks_like_game_root(self, root: Path) -> bool:
        if re.search(
            r"(?i)(?:game|steam|xbox|steamrip|repack|gta|spider.?man|assassin|"
            r"resident.?evil|minecraft|cyberpunk|forza|fifa|elden|tekken|witcher|"
            r"far.?cry|call.?of.?duty|need.?for.?speed)", root.name,
        ):
            return True
        # Arbitrarily named unpacked folders are accepted when they expose a
        # substantial executable near the root. This probe is bounded to two
        # levels and never becomes an unbounded whole-disk crawl.
        root_depth = len(root.parts)
        visited = 0
        try:
            for current, dirs, files in os.walk(root):
                visited += 1
                depth = len(Path(current).parts) - root_depth
                dirs[:] = [
                    name for name in dirs
                    if name.lower() not in self._SKIP_DIR_PARTS
                    and not self._AUXILIARY_GAME_DIR.match(name)
                    and depth < 2
                ]
                if visited > 80:
                    return False
                for filename in files:
                    if filename.lower().endswith(".exe") and not self._BAD_EXE.search(filename):
                        try:
                            if (Path(current) / filename).stat().st_size >= 20_000_000:
                                return True
                        except OSError:
                            continue
        except OSError:
            pass
        return False

    def _name_for_exe(self, exe: Path, scan_root: Path) -> str:
        current = exe.parent
        while current != scan_root.parent:
            cleaned = self._display_name(current.name)
            if (cleaned.lower() not in self._GENERIC_DIRS and cleaned
                    and not self._TECH_DIR.match(cleaned)):
                return cleaned
            if current == scan_root:
                break
            current = current.parent
        return self._display_name(exe.stem)

    def _direct_entries(self) -> list[GameEntry]:
        found: list[GameEntry] = []
        for root in self._scan_roots():
            root_depth = len(root.parts)
            visited = 0
            try:
                for current, dirs, files in os.walk(root):
                    visited += 1
                    depth = len(Path(current).parts) - root_depth
                    dirs[:] = [
                        name for name in dirs
                        if name.lower() not in self._SKIP_DIR_PARTS
                        and not self._AUXILIARY_GAME_DIR.match(name)
                        and depth < 3
                    ]
                    if visited > 350:
                        dirs[:] = []
                    for filename in files:
                        if not filename.lower().endswith(".exe") or self._BAD_EXE.search(filename):
                            continue
                        exe = Path(current) / filename
                        try:
                            size = exe.stat().st_size
                        except OSError:
                            continue
                        if size < 750_000:
                            continue
                        name = self._name_for_exe(exe, root)
                        found.append(GameEntry(
                            name=name,
                            launch=str(exe),
                            install_dir=str(exe.parent),
                            source="disk",
                            modified=max(exe.stat().st_mtime, exe.parent.stat().st_mtime),
                        ))
            except OSError:
                continue
        return found

    def _steam_entries(self) -> list[GameEntry]:
        entries: list[GameEntry] = []
        libraries: list[Path] = []
        for drive in self._fixed_drives():
            libraries.extend((drive / "SteamLibrary", drive / "Program Files (x86)" / "Steam"))
        steam_path = self._environ.get("VESPER_STEAM_PATH", "")
        if steam_path:
            libraries.append(Path(steam_path))
        for library in list(dict.fromkeys(libraries)):
            steamapps = library / "steamapps"
            if not steamapps.is_dir():
                continue
            for manifest in steamapps.glob("appmanifest_*.acf"):
                try:
                    text = manifest.read_text(encoding="utf-8", errors="replace")
                    name_m = re.search(r'"name"\s+"([^"]+)"', text)
                    app_m = re.search(r'"appid"\s+"(\d+)"', text)
                    dir_m = re.search(r'"installdir"\s+"([^"]+)"', text)
                    if name_m and app_m:
                        install = steamapps / "common" / (dir_m.group(1) if dir_m else name_m.group(1))
                        entries.append(GameEntry(
                            name=name_m.group(1), launch=f"steam://rungameid/{app_m.group(1)}",
                            install_dir=str(install), source="steam",
                            modified=manifest.stat().st_mtime, protocol=True,
                        ))
                except OSError:
                    continue
        return entries

    def _epic_entries(self) -> list[GameEntry]:
        entries: list[GameEntry] = []
        program_data = Path(self._environ.get("PROGRAMDATA", r"C:\ProgramData"))
        manifests = program_data / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests"
        if not manifests.is_dir():
            return entries
        for manifest in manifests.glob("*.item"):
            try:
                row = json.loads(manifest.read_text(encoding="utf-8", errors="replace"))
                name = row.get("DisplayName")
                app = row.get("AppName")
                if name and app and row.get("bIsApplication", True) is not False:
                    entries.append(GameEntry(
                        name=str(name),
                        launch=f"com.epicgames.launcher://apps/{app}?action=launch&silent=true",
                        install_dir=str(row.get("InstallLocation", "")), source="epic",
                        modified=manifest.stat().st_mtime, protocol=True,
                    ))
            except (OSError, ValueError):
                continue
        return entries

    def refresh(self) -> list[GameEntry]:
        with self._lock:
            if self._refreshing:
                return list(self._entries)
            self._refreshing = True
        try:
            candidates = self._steam_entries() + self._epic_entries() + self._direct_entries()
            best: dict[str, GameEntry] = {}
            for entry in candidates:
                key = self._key(entry.name)
                if not key:
                    continue
                old = best.get(key)
                # Prefer launcher manifests, otherwise the largest/most direct executable.
                if old is None or (entry.protocol and not old.protocol):
                    best[key] = entry
                elif not old.protocol and not entry.protocol:
                    try:
                        if Path(entry.launch).stat().st_size > Path(old.launch).stat().st_size:
                            best[key] = entry
                    except OSError:
                        pass
            entries = sorted(best.values(), key=lambda item: item.modified, reverse=True)
            with self._lock:
                self._entries = entries
            self._save_cache(entries)
            return list(entries)
        finally:
            with self._lock:
                self._refreshing = False

    def refresh_async(self) -> None:
        with self._lock:
            if self._refreshing:
                return
        threading.Thread(target=self.refresh, name="vesper-game-scan", daemon=True).start()

    def games(self) -> list[GameEntry]:
        with self._lock:
            return list(self._entries)

    def find(self, query: str) -> tuple[GameEntry | None, list[GameEntry]]:
        query_key = self._key(query)
        if not query_key:
            return None, []
        scored: list[tuple[float, GameEntry]] = []
        for entry in self.games():
            key = self._key(entry.name)
            if key == query_key:
                score = 1.0
            elif query_key in key or key in query_key:
                score = 0.92
            else:
                score = SequenceMatcher(None, query_key, key).ratio()
            if score >= 0.56:
                scored.append((score, entry))
        scored.sort(key=lambda row: (row[0], row[1].modified), reverse=True)
        if not scored:
            return None, []
        if len(scored) > 1 and scored[0][0] < 0.86 and scored[0][0] - scored[1][0] < 0.10:
            return None, [row[1] for row in scored[:4]]
        return scored[0][1], [row[1] for row in scored[:4]]

    def has_game(self, query: str) -> bool:
        match, _ = self.find(query)
        return match is not None

    def open_game(self, query: str) -> LaunchResult:
        match, alternatives = self.find(query)
        if match is None:
            if alternatives:
                names = ", ".join(entry.name for entry in alternatives)
                return LaunchResult(False, "game", query, message=f"Game name ambiguous hai: {names}.")
            return LaunchResult(
                False, "game", query,
                message=f"'{query}' game index mein nahi mila. 'games scan karo' bolkar refresh kar sakte ho.",
            )
        try:
            if match.protocol:
                if not self._startfile:
                    raise RuntimeError("Windows protocol launcher unavailable")
                self._startfile(match.launch)
            else:
                try:
                    process = self._popen([match.launch], cwd=match.install_dir)
                except OSError as exc:
                    if getattr(exc, "winerror", None) != 740 or self._platform != "nt":
                        raise
                    shell_execute = self._shell_execute
                    if shell_execute is None:
                        import ctypes
                        shell_execute = ctypes.windll.shell32.ShellExecuteW
                    result = int(shell_execute(
                        None, "runas", match.launch, None, match.install_dir, 1
                    ))
                    if result <= 32:
                        raise RuntimeError(
                            f"Windows elevation request failed with code {result}"
                        ) from exc
                    return LaunchResult(
                        True, "game", query, match.launch,
                        f"{match.name} ke liye administrator approval khola hai. "
                        "UAC mein Yes karte hi game launch hoga.",
                    )
                if hasattr(process, "poll") and process.poll() not in (None, 0):
                    raise RuntimeError(f"process exited with code {process.poll()}")
            return LaunchResult(
                True, "game", query, match.launch,
                f"{match.name} launch kar diya.",
            )
        except Exception as exc:
            return LaunchResult(
                False, "game", query, match.launch,
                f"{match.name} launch nahi hua: {exc}",
            )


_OPEN_PREFIX = (
    r"(?:please\s+)?(?:open|launch|start|run|bring\s+up|visit|go\s+to|"
    r"navigate\s+to|khol(?:o)?|khol\s+do|chalao|chalu\s+karo|"
    r"open\s+karo|खोलो|खोल\s+दो)"
)
_OPEN_SUFFIX = (
    r"(?:open|launch|start)\s+(?:karo|kar\s+do)|"
    r"khol(?:o)?|khol\s+do|chalao|chalu\s+karo|खोलो|खोल\s+दो"
)


def parse_open_request(text: str) -> OpenRequest | None:
    """Extract a simple launch request without stealing richer Vesper intents."""
    raw = re.sub(r"\s+", " ", (text or "").strip()).strip(" .!?")
    if not raw:
        return None
    # Location fillers from Hinglish voice input describe where to launch; they
    # are not part of the app name ("file manager kholo Windows par").
    raw = re.sub(
        r"^(?:windows|desktop)\s+(?:par|pe|mein|me|on|in)\s+",
        "", raw, flags=re.I,
    )
    raw = re.sub(
        r"\s+(?:(?:on|in)\s+(?:windows|desktop)|(?:windows|desktop)\s+(?:par|pe|mein|me))$",
        "", raw, flags=re.I,
    ).strip()
    lower = raw.lower()
    blocked = (
        "typing mode", "workflow", "gesture control", "finger scan", "focus mode",
        "background music", "last built app", "latest built app", "vesper app",
    )
    if any(value in lower for value in blocked):
        return None
    if re.search(r"\b(?:first|second|third|fourth|last)\s+(?:one|result)\b", lower):
        return None
    if re.search(r"\b(?:book|fill|download|save page|autonomously)\b", lower):
        return None

    preferred = "auto"
    if re.search(r"\b(?:website|web\s*site|site|url|webpage|browser)\b", lower):
        preferred = "website"
    elif re.search(r"\b(?:app|application|software|program)\b", lower):
        preferred = "app"

    match = re.match(rf"^{_OPEN_PREFIX}\s+(.+)$", raw, re.I)
    if not match:
        match = re.match(rf"^(.+?)\s+(?:{_OPEN_SUFFIX})$", raw, re.I)
    if not match:
        return None

    target = match.group(1).strip(" \"'")
    target = re.sub(
        r"^(?:the\s+)?(?:website|web\s*site|site|url|webpage|app|application|software|program|folder|path)\s+",
        "",
        target,
        flags=re.I,
    )
    target = re.sub(r"^the\s+", "", target, flags=re.I)
    target = re.sub(
        r"\s+(?:website|web\s*site|site|url|webpage|app|application|software|program)$",
        "",
        target,
        flags=re.I,
    ).strip(" \"'")
    target = re.sub(r"\s+(?:please|for\s+me)$", "", target, flags=re.I).strip()
    if not target or target.lower() in {"app", "website", "site", "something"}:
        return OpenRequest("", preferred)
    return OpenRequest(target, preferred)


class DesktopLauncher:
    """Resolve and launch common targets without shell-string execution."""

    def __init__(
        self,
        *,
        startfile: Callable[[str], object] | None = None,
        popen: Callable[..., subprocess.Popen] | None = None,
        run: Callable[..., subprocess.CompletedProcess] | None = None,
        which: Callable[[str], str | None] | None = None,
        platform_name: str | None = None,
        environ: dict[str, str] | None = None,
    ) -> None:
        self._startfile = startfile if startfile is not None else getattr(os, "startfile", None)
        self._popen = popen or subprocess.Popen
        self._run = run or subprocess.run
        self._which = which or shutil.which
        self._platform = platform_name or os.name
        self._environ = environ or os.environ
        self._start_apps: list[tuple[str, str]] | None = None

    @staticmethod
    def _key(value: str) -> str:
        value = re.sub(r"\.(?:exe|lnk|url)$", "", value.strip().lower())
        return re.sub(r"[^a-z0-9]+", " ", value).strip()

    @staticmethod
    def _looks_like_url(value: str) -> bool:
        return bool(
            re.match(r"^(?:https?://)", value, re.I)
            or re.match(r"^(?:localhost|127\.0\.0\.1|\[::1\])(?::\d+)?(?:/.*)?$", value, re.I)
            or re.match(r"^[a-z0-9][a-z0-9.-]*\.[a-z]{2,}(?::\d+)?(?:/.*)?$", value, re.I)
        )

    @staticmethod
    def _normalise_url(value: str) -> str:
        return value if re.match(r"^https?://", value, re.I) else f"https://{value}"

    def catalog(self) -> dict:
        return {
            "apps": sorted(set(APP_EXECUTABLES) | set(APP_PROTOCOLS)),
            "websites": sorted(WEBSITE_ALIASES),
            "folders": sorted(FOLDER_ALIASES),
            "supports": ["installed apps", "Start Menu apps", "websites", "URLs", "files", "folders"],
        }

    def open_target(self, target: str, preferred_kind: str = "auto") -> LaunchResult:
        original = (target or "").strip().strip("\"'")
        if not original:
            return LaunchResult(
                False, "unknown", original,
                message="Kya open karna hai? App name, website, URL, file ya folder bolo.",
            )
        expanded = os.path.expandvars(os.path.expanduser(original))
        path = Path(expanded)
        if path.exists():
            return self._open_path(path, original)

        key = self._key(original)
        if key in FOLDER_ALIASES:
            home = Path(self._environ.get("USERPROFILE") or Path.home())
            folder = home / FOLDER_ALIASES[key] if FOLDER_ALIASES[key] else home
            if folder.exists():
                return self._open_path(folder, original)
        if preferred_kind != "app":
            url = WEBSITE_ALIASES.get(key)
            if url:
                return self._open_url(url, original)
            if self._looks_like_url(original):
                return self._open_url(self._normalise_url(original), original)
            if preferred_kind == "website":
                guessed = re.sub(r"\s+", "", key)
                if guessed and re.fullmatch(r"[a-z0-9-]+", guessed):
                    return self._open_url(f"https://www.{guessed}.com", original)

        app_result = self._open_app(original, key)
        if app_result.ok or preferred_kind == "app":
            return app_result

        # An unknown one-word target after "open" is usually a site name.  Only
        # make the .com guess after installed-app discovery has definitely failed.
        if re.fullmatch(r"[a-z0-9-]+", key):
            return self._open_url(f"https://www.{key}.com", original)
        return app_result

    def _open_path(self, path: Path, original: str) -> LaunchResult:
        if self._platform != "nt" or not self._startfile:
            return LaunchResult(False, "path", original, str(path), "Windows file opener unavailable.")
        try:
            self._startfile(str(path))
            kind = "folder" if path.is_dir() else "file"
            return LaunchResult(True, kind, original, str(path), f"{path.name or path} open kar diya.")
        except Exception as exc:
            return LaunchResult(False, "path", original, str(path), f"Path open nahi hua: {exc}")

    def _open_url(self, url: str, original: str) -> LaunchResult:
        try:
            # VESPER's browser-origin actions must appear in a visible Chrome
            # window. ``startfile(url)`` delegates to the Windows default app,
            # which on this machine can hand it to Edge/Bing instead.
            chrome = self._resolve_executable("chrome.exe") if self._platform == "nt" else None
            if chrome:
                process = self._popen([chrome, "--new-window", url])
                if hasattr(process, "poll") and process.poll() not in (None, 0):
                    raise RuntimeError(f"Chrome exited with code {process.poll()}")
            elif self._platform == "nt" and self._startfile:
                self._startfile(url)
            elif not webbrowser.open_new_tab(url):
                raise RuntimeError("default browser rejected the URL")
            return LaunchResult(True, "website", original, url, f"Website open kar di: {url}")
        except Exception as exc:
            return LaunchResult(False, "website", original, url, f"Website open nahi hui: {exc}")

    def _open_app(self, original: str, key: str) -> LaunchResult:
        protocol = APP_PROTOCOLS.get(key)
        if protocol and self._platform == "nt" and self._startfile:
            try:
                self._startfile(protocol)
                return LaunchResult(True, "app", original, protocol, f"{original} open kar diya.")
            except Exception:
                if key == "whatsapp":
                    return self._open_url(WEBSITE_ALIASES["whatsapp web"], original)
                if key == "spotify":
                    return self._open_url(WEBSITE_ALIASES["spotify web"], original)

        aliases = APP_EXECUTABLES.get(key, ())
        for candidate in aliases:
            executable = self._resolve_executable(candidate)
            if executable:
                return self._spawn_app(executable, original)

        shortcut = self._find_start_menu_shortcut(key)
        if shortcut and self._startfile:
            try:
                self._startfile(str(shortcut))
                return LaunchResult(True, "app", original, str(shortcut), f"{original} open kar diya.")
            except Exception:
                pass

        start_app = self._find_start_app(key)
        if start_app:
            name, app_id = start_app
            try:
                self._popen(["explorer.exe", rf"shell:AppsFolder\{app_id}"])
                return LaunchResult(True, "app", original, app_id, f"{name} open kar diya.")
            except Exception:
                pass

        direct = self._resolve_executable(original if original.lower().endswith(".exe") else f"{original}.exe")
        if direct:
            return self._spawn_app(direct, original)
        return LaunchResult(
            False,
            "app",
            original,
            message=(
                f"'{original}' installed apps ya Start Menu mein nahi mila. "
                "Exact app name, URL, ya full path bolo."
            ),
        )

    def _spawn_app(self, executable: str, original: str) -> LaunchResult:
        try:
            process = self._popen([executable])
            if hasattr(process, "poll") and process.poll() not in (None, 0):
                raise RuntimeError(f"process exited with code {process.poll()}")
            return LaunchResult(True, "app", original, executable, f"{original} open kar diya.")
        except Exception as exc:
            return LaunchResult(False, "app", original, executable, f"{original} open nahi hua: {exc}")

    def _resolve_executable(self, candidate: str) -> str | None:
        expanded = os.path.expandvars(candidate)
        if Path(expanded).is_file():
            return str(Path(expanded))
        found = self._which(candidate)
        if found:
            return found
        for hint in INSTALL_HINTS.get(candidate.lower(), ()):
            resolved = os.path.expandvars(hint)
            if Path(resolved).is_file():
                return resolved
        if self._platform == "nt":
            try:
                import winreg
                for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                    for base in (
                        r"Software\Microsoft\Windows\CurrentVersion\App Paths",
                        r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths",
                    ):
                        try:
                            with winreg.OpenKey(hive, rf"{base}\{candidate}") as handle:
                                value, _ = winreg.QueryValueEx(handle, None)
                            if value and Path(value).is_file():
                                return value
                        except OSError:
                            continue
            except Exception:
                pass
        return None

    def _start_menu_roots(self) -> list[Path]:
        values = (
            self._environ.get("APPDATA", ""),
            self._environ.get("PROGRAMDATA", ""),
        )
        return [
            Path(value) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            for value in values if value
        ]

    def _find_start_menu_shortcut(self, key: str) -> Path | None:
        exact: list[Path] = []
        fuzzy: list[Path] = []
        for root in self._start_menu_roots():
            if not root.is_dir():
                continue
            try:
                for suffix in ("*.lnk", "*.url"):
                    for item in root.rglob(suffix):
                        item_key = self._key(item.stem)
                        if item_key == key:
                            exact.append(item)
                        elif key and (key in item_key or item_key in key):
                            fuzzy.append(item)
            except OSError:
                continue
        return (exact or fuzzy or [None])[0]

    def _load_start_apps(self) -> list[tuple[str, str]]:
        if self._start_apps is not None:
            return self._start_apps
        self._start_apps = []
        if self._platform != "nt":
            return self._start_apps
        command = (
            "Get-StartApps | Select-Object Name,AppID | "
            "ConvertTo-Json -Compress"
        )
        try:
            completed = self._run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                capture_output=True,
                text=True,
                timeout=8,
                encoding="utf-8",
                errors="replace",
            )
            if completed.returncode != 0 or not completed.stdout.strip():
                return self._start_apps
            raw = json.loads(completed.stdout)
            rows = raw if isinstance(raw, list) else [raw]
            self._start_apps = [
                (str(row.get("Name", "")), str(row.get("AppID", "")))
                for row in rows if row.get("Name") and row.get("AppID")
            ]
        except Exception:
            pass
        return self._start_apps

    def _find_start_app(self, key: str) -> tuple[str, str] | None:
        exact: list[tuple[str, str]] = []
        fuzzy: list[tuple[str, str]] = []
        for item in self._load_start_apps():
            item_key = self._key(item[0])
            if item_key == key:
                exact.append(item)
            elif key and (key in item_key or item_key in key):
                fuzzy.append(item)
        return (exact or fuzzy or [None])[0]
