"""Local download monitoring, safe archive extraction, and requested moves.

The manager never downloads content itself.  It observes browser/download files
already present on the PC and performs only explicit local extract/move actions.
"""
from __future__ import annotations

import os
import re
import shutil
import sqlite3
import subprocess
import tarfile
import threading
import time
import zipfile
from pathlib import Path
from typing import Optional


PARTIAL_SUFFIXES = (
    ".crdownload", ".part", ".partial", ".download", ".opdownload",
    ".aria2", ".tmp", ".!qb",
)
ARCHIVE_SUFFIXES = (
    ".zip", ".rar", ".7z", ".rar.001", ".7z.001", ".zip.001", ".tar", ".tar.gz",
    ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz",
)
LATEST_WORDS = {
    "", "download", "downloaded file", "download file", "latest",
    "latest download", "last download", "recent download", "archive",
    "latest archive", "last archive", "file", "it", "this", "isko", "ise",
}


def _clean_phrase(value: str) -> str:
    value = (value or "").strip().strip("\"'").strip()
    value = re.sub(
        r"^(?:the|my|meri|mera|mere|jo|wali|wala|downloaded)\s+", "",
        value,
        flags=re.I,
    )
    value = re.sub(
        r"\s+(?:please|pls|karo|kar do|kardo|karna|krdo|kar|do)$", "",
        value,
        flags=re.I,
    )
    return value.strip()


def parse_download_command(text: str) -> Optional[dict]:
    """Parse deterministic English/Hinglish download-management commands."""
    raw = (text or "").strip()
    lower = re.sub(r"\s+", " ", raw.lower()).strip()
    if not lower:
        return None

    action_context = bool(re.search(
        r"\b(?:download|downloads|downloaded|archive|zip|rar|7z|tar|"
        r"crdownload|part|extract|unzip|unpack)\b", lower
    ))

    # Extraction is checked before status because "download complete ho gaya,
    # extract karo" contains both a completion word and an extract action.
    if re.search(r"\b(?:extract|unzip|unpack)\b", lower):
        source = ""
        destination = ""
        patterns = (
            r"^(?:extract|unzip|unpack)\s+(.+?)\s+(?:to|into)\s+(.+)$",
            r"^(.+?)\s+(?:ko\s+)?(?:extract|unzip|unpack)\s+(?:to|into|in|me|mein|m)\s+(.+)$",
            r"^(.+?)\s+ko\s+(?:extract|unzip|unpack)\s+(.+?)\s+(?:me|mein|m)$",
            r"^(?:extract|unzip|unpack)\s+(.+)$",
            r"^(.+?)\s+(?:ko\s+)?(?:extract|unzip|unpack)(?:\s+karo|\s+kar\s*do|\s+krdo)?$",
        )
        for index, pattern in enumerate(patterns):
            match = re.search(pattern, raw, flags=re.I)
            if not match:
                continue
            source = _clean_phrase(match.group(1))
            if index < 3:
                destination = _clean_phrase(match.group(2))
            break
        if re.search(r"\b(?:rar|archive)\b", source, flags=re.I) and re.search(
            r"\b(?:part|parts|volume|volumes)\b", source, flags=re.I
        ):
            multipart_base = re.sub(
                r"\b(?:latest|last|recent|download|downloaded|all|saare|sare|"
                r"sabhi|sab|rar|archive|part|parts|volume|volumes|ke|ki|ka|"
                r"ek|single|file|folder|me|mein|m)\b",
                " ",
                source,
                flags=re.I,
            )
            multipart_base = re.sub(r"\s+", " ", multipart_base).strip(" ._-")
            source = multipart_base or "latest download"
        source = re.sub(
            r"^(?:latest|last|recent)\s+(?:downloaded\s+)?(?:file|download|archive)$",
            "latest download",
            source,
            flags=re.I,
        )
        return {
            "intent": "download_extract",
            "source": source or "latest download",
            "destination": destination,
        }

    if re.search(r"\b(?:move|shift|transfer)\b", lower) and (
            action_context or re.search(r"\b(?:latest|last|recent)\s+file\b", lower)):
        source = ""
        destination = ""
        patterns = (
            r"^(?:move|shift|transfer)\s+(.+?)\s+(?:to|into|in|me|mein|m)\s+(.+)$",
            r"^downloads?\s+(?:me|mein|m)\s+jo\s+(.+?)(?:\s+hai)?\s+usko\s+(.+?)\s+(?:me|mein|m|to|into)\s+(?:move|shift|transfer)(?:\s+karo|\s+kar\s*do|\s+krdo)?$",
            r"^(.+?)\s+ko\s+(.+?)\s+(?:me|mein|m|to|into)\s+(?:move|shift|transfer)(?:\s+karo|\s+kar\s*do|\s+krdo)?$",
        )
        for pattern in patterns:
            match = re.search(pattern, raw, flags=re.I)
            if match:
                source = _clean_phrase(match.group(1))
                destination = _clean_phrase(match.group(2))
                break
        if source and destination:
            return {
                "intent": "download_move",
                "source": source,
                "destination": destination,
            }

    if re.search(r"\b(?:download|downloads|downloading)\b", lower) and re.search(
        r"\b(?:status|progress|speed|percent|percentage|kitna|kitni|check|"
        r"complete|completed|hua|ho raha|ho rha|chal raha|dekh|bata)\b",
        lower,
    ):
        return {"intent": "download_status", "limit": 5}

    return None


class DownloadManager:
    """Observe Downloads and safely act on a user-selected completed item."""

    def __init__(
        self,
        downloads_dir: Optional[Path] = None,
        drive_root: Optional[Path] = None,
    ):
        self.downloads_dir = Path(downloads_dir or (Path.home() / "Downloads")).resolve()
        if drive_root is not None:
            self.drive_root = Path(drive_root).resolve()
        elif os.name == "nt":
            self.drive_root = Path(os.environ.get("SystemDrive", "C:") + "\\")
        else:
            self.drive_root = Path("/")
        self._snapshots: dict[str, tuple[int, float]] = {}
        self._jobs: list[dict] = []
        self._lock = threading.RLock()

    @staticmethod
    def human_size(size: int) -> str:
        value = float(max(0, size))
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if value < 1024 or unit == "TB":
                return f"{value:.0f} {unit}" if unit in {"B", "KB"} else f"{value:.1f} {unit}"
            value /= 1024
        return f"{value:.1f} TB"

    @staticmethod
    def _is_partial(path: Path) -> bool:
        return path.name.lower().endswith(PARTIAL_SUFFIXES)

    @staticmethod
    def _archive_kind(path: Path) -> str:
        lower = path.name.lower()
        if re.search(r"\.part\d+\.rar$", lower):
            return "external"
        if re.search(r"\.r\d{2,3}$", lower):
            return "external"
        if re.search(r"\.(?:rar|7z|zip)\.\d{3,}$", lower):
            return "external"
        for suffix in sorted(ARCHIVE_SUFFIXES, key=len, reverse=True):
            if lower.endswith(suffix):
                if suffix == ".zip":
                    return "zip"
                if suffix in {".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz"}:
                    return "tar"
                return "external"
        return ""

    @staticmethod
    def _volume_info(path: Path) -> Optional[tuple[str, str, int]]:
        """Return multipart family, first-volume name, and 1-based volume index."""
        name = path.name
        match = re.match(r"^(?P<base>.+)\.part(?P<number>\d+)\.rar$", name, flags=re.I)
        if match:
            number = match.group("number")
            first = f"{match.group('base')}.part{1:0{len(number)}d}.rar"
            return "part-rar", first, int(number)

        match = re.match(
            r"^(?P<base>.+\.(?:rar|7z|zip))\.(?P<number>\d{3,})$",
            name,
            flags=re.I,
        )
        if match:
            number = match.group("number")
            first = f"{match.group('base')}.{1:0{len(number)}d}"
            return "numeric-split", first, int(number)

        match = re.match(r"^(?P<base>.+)\.r(?P<number>\d{2,3})$", name, flags=re.I)
        if match:
            return "old-rar", f"{match.group('base')}.rar", int(match.group("number")) + 2

        if name.lower().endswith(".rar"):
            return "old-rar", name, 1
        return None

    @classmethod
    def _first_volume(cls, path: Path) -> Path:
        info = cls._volume_info(path)
        return path.with_name(info[1]) if info else path

    @staticmethod
    def _partial_target_name(path: Path) -> str:
        lower = path.name.lower()
        for suffix in sorted(PARTIAL_SUFFIXES, key=len, reverse=True):
            if lower.endswith(suffix):
                return path.name[:-len(suffix)]
        return path.name

    def _multipart_issue(self, archive: Path) -> str:
        """Explain why a multipart set is not ready, or return an empty string."""
        source_info = self._volume_info(archive)
        if not source_info:
            return ""
        family, first_name, _ = source_info
        first_path = archive.with_name(first_name)
        if not first_path.is_file():
            return f"multipart archive ka first volume missing hai: {first_name}"

        indices: set[int] = set()
        try:
            siblings = list(archive.parent.iterdir())
        except OSError as exc:
            return f"multipart archive folder read nahi hua: {exc}"
        for sibling in siblings:
            target_name = self._partial_target_name(sibling)
            info = self._volume_info(sibling.with_name(target_name))
            if not info:
                continue
            sibling_family, sibling_first, index = info
            if sibling_family != family or sibling_first.casefold() != first_name.casefold():
                continue
            if sibling.is_file() and self._is_partial(sibling):
                return f"'{target_name}' abhi Chrome se download ho raha hai"
            if sibling.is_file():
                indices.add(index)

        if indices:
            missing = [index for index in range(1, max(indices) + 1) if index not in indices]
            if missing:
                missing_text = ", ".join(str(index) for index in missing[:5])
                return f"multipart archive volume {missing_text} missing hai"
        return ""

    def _walk_downloads(self, max_depth: int = 2, max_items: int = 5000) -> list[Path]:
        if not self.downloads_dir.is_dir():
            return []
        found: list[Path] = []
        queue: list[tuple[Path, int]] = [(self.downloads_dir, 0)]
        while queue and len(found) < max_items:
            directory, depth = queue.pop(0)
            try:
                children = list(directory.iterdir())
            except OSError:
                continue
            for child in children:
                found.append(child)
                if child.is_dir() and depth < max_depth:
                    queue.append((child, depth + 1))
                if len(found) >= max_items:
                    break
        return found

    @staticmethod
    def _chromium_history_files() -> list[tuple[str, Path]]:
        local = Path(os.environ.get("LOCALAPPDATA", ""))
        if not local.is_dir():
            return []
        families = (
            ("Chrome", local / "Google" / "Chrome" / "User Data"),
            ("Edge", local / "Microsoft" / "Edge" / "User Data"),
            ("Brave", local / "BraveSoftware" / "Brave-Browser" / "User Data"),
        )
        histories: list[tuple[str, Path]] = []
        for browser, root in families:
            if not root.is_dir():
                continue
            for profile in root.iterdir():
                if profile.name != "Default" and not profile.name.startswith("Profile "):
                    continue
                history = profile / "History"
                if history.is_file():
                    histories.append((browser, history))
        return histories

    def _browser_downloads(self) -> list[dict]:
        rows: list[dict] = []
        for browser, history in self._chromium_history_files():
            connection = None
            try:
                uri = "file:" + history.as_posix() + "?mode=ro&immutable=1"
                connection = sqlite3.connect(uri, uri=True, timeout=0.2)
                columns = {
                    row[1] for row in connection.execute("PRAGMA table_info(downloads)")
                }
                wanted = (
                    "current_path", "target_path", "total_bytes", "received_bytes",
                    "state", "start_time", "end_time", "tab_url",
                )
                selected = [name for name in wanted if name in columns]
                if not {"target_path", "state"}.issubset(selected):
                    continue
                query = (
                    f"SELECT {','.join(selected)} FROM downloads "
                    "ORDER BY start_time DESC LIMIT 25"
                )
                for values in connection.execute(query):
                    item = dict(zip(selected, values))
                    item["browser"] = browser
                    rows.append(item)
            except (OSError, sqlite3.Error):
                continue
            finally:
                if connection is not None:
                    connection.close()
        return rows

    def _speed_for(self, path: Path, size: int) -> float:
        now = time.monotonic()
        key = os.path.normcase(str(path))
        previous = self._snapshots.get(key)
        self._snapshots[key] = (size, now)
        if not previous or now <= previous[1] or size < previous[0]:
            return 0.0
        return (size - previous[0]) / (now - previous[1])

    def status_data(self, limit: int = 5) -> dict:
        limit = max(1, min(int(limit or 5), 10))
        paths = self._walk_downloads()
        partial_paths = [path for path in paths if path.is_file() and self._is_partial(path)]
        browser_rows = self._browser_downloads()
        browser_by_path: dict[str, dict] = {}
        for row in browser_rows:
            for field in ("current_path", "target_path"):
                value = row.get(field)
                if value:
                    browser_by_path[os.path.normcase(str(Path(value)))] = row

        active: list[dict] = []
        seen: set[str] = set()
        for path in partial_paths:
            try:
                size = path.stat().st_size
                modified = path.stat().st_mtime
            except OSError:
                continue
            row = browser_by_path.get(os.path.normcase(str(path)), {})
            target_value = row.get("target_path") or str(path)
            target = Path(target_value)
            total = max(0, int(row.get("total_bytes") or 0))
            received = max(size, int(row.get("received_bytes") or 0))
            speed = self._speed_for(path, received)
            state = "downloading"
            if not row and time.time() - modified > 180:
                state = "paused_or_stalled"
            key = os.path.normcase(str(target))
            seen.add(key)
            active.append({
                "name": target.name or path.name,
                "path": str(target),
                "partial_path": str(path),
                "state": state,
                "received_bytes": received,
                "total_bytes": total,
                "percent": round(received * 100 / total, 1) if total > 0 else None,
                "speed_bps": round(speed),
                "browser": row.get("browser", ""),
                "modified_at": modified,
            })

        for row in browser_rows:
            if int(row.get("state") or 0) != 0:
                continue
            target = Path(row.get("target_path") or row.get("current_path") or "")
            if not target.name:
                continue
            key = os.path.normcase(str(target))
            if key in seen:
                continue
            received = max(0, int(row.get("received_bytes") or 0))
            total = max(0, int(row.get("total_bytes") or 0))
            active.append({
                "name": target.name,
                "path": str(target),
                "partial_path": str(row.get("current_path") or ""),
                "state": "downloading",
                "received_bytes": received,
                "total_bytes": total,
                "percent": round(received * 100 / total, 1) if total > 0 else None,
                "speed_bps": 0,
                "browser": row.get("browser", ""),
                "modified_at": time.time(),
            })
            seen.add(key)

        completed = []
        top_level_paths = [
            path for path in paths if path.parent == self.downloads_dir
        ]
        completed_paths = top_level_paths or paths
        for path in completed_paths:
            if not path.is_file() or self._is_partial(path):
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            completed.append({
                "name": path.name,
                "path": str(path),
                "size_bytes": stat.st_size,
                "modified_at": stat.st_mtime,
                "archive": bool(self._archive_kind(path)),
            })
        completed.sort(key=lambda item: item["modified_at"], reverse=True)
        active.sort(key=lambda item: item["modified_at"], reverse=True)

        with self._lock:
            jobs = [dict(job) for job in self._jobs[-5:]]
        return {
            "downloads_dir": str(self.downloads_dir),
            "active": active[:limit],
            "completed": completed[:limit],
            "jobs": jobs,
        }

    def status(self, limit: int = 5) -> str:
        data = self.status_data(limit)
        sections: list[str] = []
        if data["active"]:
            active_parts = []
            for item in data["active"]:
                received = self.human_size(item["received_bytes"])
                if item["percent"] is not None:
                    detail = (
                        f"{item['percent']:.1f}% "
                        f"({received} / {self.human_size(item['total_bytes'])})"
                    )
                else:
                    detail = f"{received} received; total size browser ne nahi batayi"
                if item["speed_bps"] > 0:
                    detail += f", {self.human_size(item['speed_bps'])}/s"
                if item["state"] == "paused_or_stalled":
                    detail += ", abhi paused ya stalled lag raha hai"
                active_parts.append(f"{item['name']} — {detail}")
            sections.append(
                f"{len(data['active'])} active download: " + "; ".join(active_parts)
            )
        else:
            sections.append("Koi active download nahi mila.")

        running_jobs = [
            job for job in data["jobs"] if job.get("state") in {"running", "queued"}
        ]
        if running_jobs:
            job_parts = []
            for job in running_jobs:
                progress = job.get("progress")
                suffix = f" {progress:.0f}%" if isinstance(progress, (int, float)) else ""
                job_parts.append(f"{job['action']} {job['source_name']}{suffix}")
            sections.append("Background work: " + ", ".join(job_parts) + ".")
        elif data["jobs"]:
            latest_job = data["jobs"][-1]
            if latest_job.get("state") == "completed":
                sections.append(
                    f"Last {latest_job['action']} job complete: "
                    f"{latest_job['source_name']}."
                )
            elif latest_job.get("state") == "failed":
                sections.append(
                    f"Last {latest_job['action']} job failed: "
                    f"{latest_job.get('message') or latest_job['source_name']}."
                )

        if data["completed"]:
            latest = ", ".join(
                f"{item['name']} ({self.human_size(item['size_bytes'])})"
                for item in data["completed"]
            )
            sections.append("Latest completed files: " + latest + ".")
        elif not data["active"]:
            sections.append("Downloads folder empty hai.")
        return " ".join(sections)

    def _resolve_source(self, value: str, archives_only: bool = False) -> Optional[Path]:
        cleaned = _clean_phrase(value)
        lower = cleaned.lower()
        explicit = Path(os.path.expandvars(os.path.expanduser(cleaned))) if cleaned else None
        if explicit and explicit.exists():
            candidate = explicit.resolve()
            first_volume = self._first_volume(candidate)
            if not archives_only or self._archive_kind(candidate):
                return first_volume if first_volume.exists() else candidate

        candidates = [
            path for path in self._walk_downloads()
            if (path.is_file() or (path.is_dir() and not archives_only))
            and not self._is_partial(path)
            and (not archives_only or bool(self._archive_kind(path)))
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda path: path.stat().st_mtime, reverse=True)
        if lower in LATEST_WORDS:
            latest_file = next((path for path in candidates if path.is_file()), None)
            selected = latest_file or candidates[0]
            first_volume = self._first_volume(selected)
            return first_volume if first_volume.exists() else selected

        needle = lower
        for prefix in ("downloads\\", "downloads/", "download folder\\", "download folder/"):
            if needle.startswith(prefix):
                needle = needle[len(prefix):]
                break
        exact = [path for path in candidates if path.name.lower() == needle]
        if exact:
            first_volume = self._first_volume(exact[0])
            return first_volume if first_volume.exists() else exact[0]
        needle_without_kind = re.sub(
            r"\s+(?:file|folder|directory|archive)$", "", needle
        ).strip()
        if needle_without_kind and needle_without_kind != needle:
            exact = [
                path for path in candidates
                if path.name.lower() == needle_without_kind
                or path.stem.lower() == needle_without_kind
            ]
            if exact:
                first_volume = self._first_volume(exact[0])
                return first_volume if first_volume.exists() else exact[0]
        partial = [path for path in candidates if needle in path.name.lower()]
        if not partial and needle_without_kind:
            partial = [
                path for path in candidates
                if needle_without_kind in path.name.lower()
            ]
        if not partial:
            return None
        first_volume = self._first_volume(partial[0])
        return first_volume if first_volume.exists() else partial[0]

    def _destination(self, value: str) -> Path:
        cleaned = _clean_phrase(value)
        lower = re.sub(r"\s+", " ", cleaned.lower())
        aliases = {
            "downloads": self.downloads_dir,
            "download folder": self.downloads_dir,
            "desktop": Path.home() / "Desktop",
            "documents": Path.home() / "Documents",
            "c": self.drive_root / "VESPER Downloads",
            "c:": self.drive_root / "VESPER Downloads",
            "c drive": self.drive_root / "VESPER Downloads",
            "c: drive": self.drive_root / "VESPER Downloads",
            "windows c": self.drive_root / "VESPER Downloads",
            "win c": self.drive_root / "VESPER Downloads",
        }
        if lower in aliases:
            return aliases[lower]
        c_folder = re.fullmatch(
            r"(?:windows\s+|win\s+)?c(?::|\s+drive)?(?:\s+(?:me|mein|m))?\s+(.+)",
            lower,
        )
        if c_folder:
            return self.drive_root / c_folder.group(1).strip("\\/ ")
        expanded = Path(os.path.expandvars(os.path.expanduser(cleaned)))
        if not expanded.is_absolute():
            raise ValueError(
                "Destination clear nahi hai. Example bolo: C:\\Games ya c drive."
            )
        return expanded.resolve()

    @staticmethod
    def _unique_path(path: Path) -> Path:
        if not path.exists():
            return path
        stem = path.stem
        suffix = path.suffix
        for index in range(1, 1000):
            candidate = path.with_name(f"{stem} ({index}){suffix}")
            if not candidate.exists():
                return candidate
        raise FileExistsError(f"Too many same-name items near {path}")

    @staticmethod
    def _path_size(path: Path) -> int:
        if path.is_file():
            return path.stat().st_size
        total = 0
        for child in path.rglob("*"):
            try:
                if child.is_file():
                    total += child.stat().st_size
            except OSError:
                continue
        return total

    def _new_job(self, action: str, source: Path, destination: Path) -> dict:
        job = {
            "id": f"{action}-{int(time.time() * 1000)}",
            "action": action,
            "source_name": source.name,
            "source": str(source),
            "destination": str(destination),
            "state": "queued",
            "progress": 0.0,
            "message": "",
        }
        with self._lock:
            self._jobs.append(job)
            self._jobs[:] = self._jobs[-20:]
        return job

    def _set_job(self, job: dict, **updates):
        with self._lock:
            job.update(updates)

    @staticmethod
    def _safe_member_path(destination: Path, member_name: str) -> bool:
        member_name = member_name.replace("\\", "/")
        if not member_name or member_name.startswith("/") or re.match(r"^[A-Za-z]:", member_name):
            return False
        candidate = (destination / member_name).resolve()
        try:
            candidate.relative_to(destination.resolve())
            return ".." not in Path(member_name).parts
        except ValueError:
            return False

    def _extract_zip(self, source: Path, destination: Path, job: dict):
        with zipfile.ZipFile(source) as archive:
            members = archive.infolist()
            for member in members:
                if not self._safe_member_path(destination, member.filename):
                    raise ValueError(f"Unsafe archive path blocked: {member.filename}")
                if member.flag_bits & 0x1:
                    raise ValueError("Password-protected ZIP needs manual password entry.")
            total = sum(max(0, member.file_size) for member in members) or 1
            free = shutil.disk_usage(destination.parent).free
            if total > free * 0.95:
                raise OSError(
                    f"Extraction needs about {self.human_size(total)}, but free space is "
                    f"{self.human_size(free)}."
                )
            done = 0
            for member in members:
                archive.extract(member, destination)
                done += max(0, member.file_size)
                self._set_job(job, progress=min(99.0, done * 100 / total))

    def _extract_tar(self, source: Path, destination: Path, job: dict):
        with tarfile.open(source) as archive:
            members = archive.getmembers()
            for member in members:
                if not self._safe_member_path(destination, member.name):
                    raise ValueError(f"Unsafe archive path blocked: {member.name}")
                if member.issym() or member.islnk() or member.isdev():
                    raise ValueError(f"Unsafe archive link/device blocked: {member.name}")
            total = sum(max(0, member.size) for member in members) or 1
            free = shutil.disk_usage(destination.parent).free
            if total > free * 0.95:
                raise OSError(
                    f"Extraction needs about {self.human_size(total)}, but free space is "
                    f"{self.human_size(free)}."
                )
            done = 0
            for member in members:
                archive.extract(member, destination, filter="data")
                done += max(0, member.size)
                self._set_job(job, progress=min(99.0, done * 100 / total))

    @staticmethod
    def _extractor() -> Optional[Path]:
        candidates = (
            Path(r"C:\Program Files\7-Zip\7z.exe"),
            Path(r"C:\Program Files (x86)\7-Zip\7z.exe"),
            Path(r"C:\Program Files\WinRAR\UnRAR.exe"),
        )
        for candidate in candidates:
            if candidate.is_file():
                return candidate
        for name in ("7z", "7zz", "UnRAR"):
            found = shutil.which(name)
            if found:
                return Path(found)
        return None

    def _extract_external(self, source: Path, destination: Path, job: dict):
        extractor = self._extractor()
        if extractor is None:
            raise RuntimeError("RAR/7z extraction ke liye 7-Zip ya WinRAR installed nahi hai.")
        if extractor.name.lower().startswith("unrar"):
            listing_command = [str(extractor), "lb", str(source)]
            command = [str(extractor), "x", "-o+", str(source), str(destination) + os.sep]
        else:
            listing_command = [str(extractor), "l", "-slt", str(source)]
            command = [str(extractor), "x", str(source), f"-o{destination}", "-y", "-bsp1"]
        listing = subprocess.run(
            listing_command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )
        if listing.returncode != 0:
            detail = (listing.stderr or listing.stdout or "archive listing failed").strip()
            raise RuntimeError(detail[-600:])
        if extractor.name.lower().startswith("unrar"):
            member_names = [
                line.strip() for line in listing.stdout.splitlines() if line.strip()
            ]
        else:
            after_header = listing.stdout.split("----------", 1)
            if len(after_header) != 2:
                raise RuntimeError("Could not validate archive member paths.")
            member_names = [
                line.split("=", 1)[1].strip()
                for line in after_header[1].splitlines()
                if line.startswith("Path =")
            ]
        for member_name in member_names:
            if not self._safe_member_path(destination, member_name):
                raise ValueError(f"Unsafe archive path blocked: {member_name}")
        process = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=21600,
        )
        if process.returncode != 0:
            detail = (process.stderr or process.stdout or "extractor failed").strip()
            raise RuntimeError(detail[-600:])

    @staticmethod
    def _archive_folder_name(source: Path) -> str:
        lower = source.name.lower()
        match = re.match(r"^(.+)\.part\d+\.rar$", source.name, flags=re.I)
        if match:
            return match.group(1)
        match = re.match(r"^(.+)\.(?:rar|7z|zip)\.\d{3,}$", source.name, flags=re.I)
        if match:
            return match.group(1)
        for suffix in sorted(ARCHIVE_SUFFIXES, key=len, reverse=True):
            if lower.endswith(suffix):
                return source.name[:-len(suffix)] or source.stem
        return source.stem

    def _run_extract(self, source: Path, destination: Path, kind: str, job: dict):
        self._set_job(job, state="running", progress=0.0)
        try:
            destination.mkdir(parents=True, exist_ok=False)
            if kind == "zip":
                self._extract_zip(source, destination, job)
            elif kind == "tar":
                self._extract_tar(source, destination, job)
            else:
                self._extract_external(source, destination, job)
            self._set_job(
                job,
                state="completed",
                progress=100.0,
                message=f"Extracted to {destination}",
            )
        except Exception as exc:
            self._set_job(job, state="failed", message=str(exc))

    def extract(
        self,
        source: str = "latest download",
        destination: str = "",
        background: Optional[bool] = None,
    ) -> str:
        explicit = Path(os.path.expandvars(os.path.expanduser(_clean_phrase(source))))
        if explicit.exists() and self._is_partial(explicit):
            return f"Extract blocked: '{explicit.name}' abhi download ho raha hai."
        archive = self._resolve_source(source, archives_only=True)
        if archive is None:
            return f"Extract failed: completed archive nahi mila: {source or 'latest download'}"
        if self._is_partial(archive):
            return f"Extract blocked: '{archive.name}' abhi download ho raha hai."
        first_volume = self._first_volume(archive)
        multipart_issue = self._multipart_issue(first_volume)
        if multipart_issue:
            return f"Extract blocked: {multipart_issue}."
        archive = first_volume
        kind = self._archive_kind(archive)
        if not kind:
            return f"Extract failed: '{archive.name}' supported ZIP/RAR/7z/TAR archive nahi hai."
        try:
            if destination:
                parent = self._destination(destination)
                target = parent / self._archive_folder_name(archive)
            else:
                target = archive.parent / self._archive_folder_name(archive)
            target.parent.mkdir(parents=True, exist_ok=True)
            target = self._unique_path(target)
        except Exception as exc:
            return f"Extract failed: {exc}"

        job = self._new_job("extracting", archive, target)
        if background is None:
            background = kind == "external" or archive.stat().st_size >= 256 * 1024 * 1024
        if background:
            threading.Thread(
                target=self._run_extract,
                args=(archive, target, kind, job),
                daemon=True,
                name=f"vesper-extract-{archive.name[:30]}",
            ).start()
            return (
                f"Extraction background me start kar diya: '{archive.name}' → '{target}'. "
                "Progress ke liye download status pucho."
            )
        self._run_extract(archive, target, kind, job)
        if job["state"] == "completed":
            return f"Extracted '{archive.name}' to '{target}'."
        return f"Extract failed: {job['message']}"

    def _run_move(self, source: Path, target: Path, job: dict):
        self._set_job(job, state="running", progress=None)
        try:
            shutil.move(str(source), str(target))
            self._set_job(
                job,
                state="completed",
                progress=100.0,
                message=f"Moved to {target}",
            )
        except Exception as exc:
            self._set_job(job, state="failed", message=str(exc))

    def move(
        self,
        source: str = "latest download",
        destination: str = "c drive",
        background: Optional[bool] = None,
    ) -> str:
        item = self._resolve_source(source, archives_only=False)
        if item is None:
            return f"Move failed: completed download nahi mila: {source or 'latest download'}"
        if self._is_partial(item):
            return f"Move blocked: '{item.name}' abhi download ho raha hai."
        try:
            folder = self._destination(destination)
            folder.mkdir(parents=True, exist_ok=True)
            if item.is_dir():
                try:
                    folder.resolve().relative_to(item.resolve())
                    return "Move blocked: folder ko usi ke andar move nahi kar sakta."
                except ValueError:
                    pass
            size = self._path_size(item)
            free = shutil.disk_usage(folder).free
            if size > free * 0.98:
                return (
                    f"Move blocked: {self.human_size(size)} chahiye, destination par "
                    f"{self.human_size(free)} free hai."
                )
            target = self._unique_path(folder / item.name)
        except Exception as exc:
            return f"Move failed: {exc}"

        job = self._new_job("moving", item, target)
        if background is None:
            background = size >= 1024 * 1024 * 1024
        if background:
            threading.Thread(
                target=self._run_move,
                args=(item, target, job),
                daemon=True,
                name=f"vesper-move-{item.name[:30]}",
            ).start()
            return (
                f"Move background me start kar diya: '{item.name}' → '{target}'. "
                "Status ke liye download status pucho."
            )
        self._run_move(item, target, job)
        if job["state"] == "completed":
            return f"Moved '{item.name}' to '{target}'."
        return f"Move failed: {job['message']}"
