"""Filesystem connector — fully working local file operations.

A small ``VESPER_FILESYSTEM_ROOT`` (default: the user's home directory) confines
writes/deletes to a sandbox so a mis-planned command can't wander off into
system files. Reads are allowed anywhere by default but can be locked to the
root with ``VESPER_FILESYSTEM_STRICT=true``.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec


class FilesystemConnector(Connector):
    name = "filesystem"

    def on_load(self) -> None:
        root = self.optional_secret("ROOT") or str(Path.home())
        self.root = Path(root).expanduser().resolve()
        self.strict = (self.optional_secret("STRICT", "false").lower()
                       in ("1", "true", "yes"))

    def health_check(self):
        return self.root.exists(), f"root={self.root}"

    def tools(self):
        return self.bind_tools([
            ToolSpec(name="filesystem.read", description="Read a text file's contents.",
                     params=[ToolParam("path", "string", "file path", required=True),
                             ToolParam("max_chars", "integer", "truncate after N chars")],
                     returns="value=file text; data.path",
                     examples=["read my notes file", "open the file X and read it"],
                     side_effects=False, handler=self._read),
            ToolSpec(name="filesystem.write", description="Write (or append to) a text file.",
                     params=[ToolParam("path", "string", "file path", required=True),
                             ToolParam("content", "string", "text to write", required=True),
                             ToolParam("append", "boolean", "append instead of overwrite")],
                     returns="value=path written; data.path",
                     examples=["save this to a file", "write a note", "create a file called X"],
                     handler=self._write),
            ToolSpec(name="filesystem.create_directory", description="Create a folder or directory safely inside the local workspace.",
                     params=[ToolParam("path", "string", "folder path or name", required=True)],
                     returns="value=created directory path; data.path",
                     examples=["create a folder named Projects", "make reports folder on desktop"],
                     handler=self._create_directory),
            ToolSpec(name="filesystem.list", description="List files in a directory.",
                     params=[ToolParam("path", "string", "directory (default: root)"),
                             ToolParam("pattern", "string", "glob pattern e.g. *.py")],
                     returns="value=newline list; data.files",
                     examples=["list my downloads", "what files are in this folder"],
                     side_effects=False, handler=self._list),
            ToolSpec(name="filesystem.search", description="Search for files by name pattern (recursive).",
                     params=[ToolParam("query", "string", "name fragment or glob", required=True),
                             ToolParam("path", "string", "base dir (default root)")],
                     returns="value=matches; data.files",
                     examples=["find a file called report", "where is my resume"],
                     side_effects=False, handler=self._search),
            ToolSpec(name="filesystem.move", description="Move or rename a file.",
                     params=[ToolParam("src", "string", "source path", required=True),
                             ToolParam("dst", "string", "destination path", required=True)],
                     returns="value=new path", handler=self._move),
            ToolSpec(name="filesystem.delete", description="Delete a file (within the sandbox root).",
                     params=[ToolParam("path", "string", "file path", required=True)],
                     returns="value=deleted path", handler=self._delete),
        ])

    # ── path safety ───────────────────────────────────────────────────────────
    def _resolve(self, path: str, *, must_be_under_root: bool) -> Path:
        p = Path(path).expanduser()
        if not p.is_absolute():
            p = self.root / p
        p = p.resolve()
        if must_be_under_root and self.root not in p.parents and p != self.root:
            raise PermissionError(f"{p} is outside the sandbox root {self.root}")
        return p

    # ── handlers ──────────────────────────────────────────────────────────────
    def _read(self, path: str, max_chars: int = 20000) -> ToolResult:
        try:
            p = self._resolve(path, must_be_under_root=self.strict)
            text = p.read_text(encoding="utf-8", errors="replace")[: int(max_chars)]
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"read failed: {e}")
        return ToolResult.success(value=text, summary=f"Read {p.name} ({len(text)} chars).",
                                  path=str(p))

    def _write(self, path: str, content: str, append: bool = False) -> ToolResult:
        try:
            p = self._resolve(path, must_be_under_root=True)
            p.parent.mkdir(parents=True, exist_ok=True)
            mode = "a" if append else "w"
            with open(p, mode, encoding="utf-8") as f:
                f.write(content if content.endswith("\n") else content + "\n")
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"write failed: {e}")
        return ToolResult.success(value=str(p),
                                  summary=f"{'Appended to' if append else 'Wrote'} {p.name}.",
                                  path=str(p))

    def _create_directory(self, path: str) -> ToolResult:
        try:
            p = self._resolve(path, must_be_under_root=True)
            p.mkdir(parents=True, exist_ok=True)
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"directory creation failed: {e}")
        return ToolResult.success(value=str(p), summary=f"Created folder {p.name}.", path=str(p))

    def _list(self, path: str = "", pattern: str = "*") -> ToolResult:
        try:
            base = self._resolve(path or str(self.root), must_be_under_root=self.strict)
            files = sorted(str(x.name) for x in base.glob(pattern or "*"))
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"list failed: {e}")
        return ToolResult.success(value="\n".join(files),
                                  summary=f"{len(files)} entries in {base}.", files=files)

    def _search(self, query: str, path: str = "") -> ToolResult:
        try:
            base = self._resolve(path or str(self.root), must_be_under_root=self.strict)
            glob = query if any(c in query for c in "*?[") else f"*{query}*"
            matches = [str(p) for p in base.rglob(glob)][:50]
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"search failed: {e}")
        return ToolResult.success(value="\n".join(matches) or "(no matches)",
                                  summary=f"{len(matches)} match(es) for {query!r}.",
                                  files=matches)

    def _move(self, src: str, dst: str) -> ToolResult:
        try:
            s = self._resolve(src, must_be_under_root=True)
            d = self._resolve(dst, must_be_under_root=True)
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(s), str(d))
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"move failed: {e}")
        return ToolResult.success(value=str(d), summary=f"Moved to {d.name}.", path=str(d))

    def _delete(self, path: str) -> ToolResult:
        try:
            p = self._resolve(path, must_be_under_root=True)
            if p.is_dir():
                return ToolResult.fail("refusing to delete a directory")
            p.unlink()
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"delete failed: {e}")
        return ToolResult.success(value=str(p), summary=f"Deleted {p.name}.")
