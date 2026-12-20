"""Persistent index of measured target folders.

Disk-friendly scanning, in order of importance:

1. Metadata only. Acetic never opens project files. Directory entries
   already carry size and modification time, so a scan reads the
   filesystem index, not file contents.
2. Cache. Measuring a target folder means enumerating tens of thousands
   of build artifacts. The result is cached against a cheap signature
   (the modification times of the target folder and its top-level
   entries, which Cargo updates on every build). An unchanged target is
   never re-walked, so repeat scans touch almost no disk.
3. Skip system, cloud-placeholder, and reparse-point directories, so a
   whole-drive scan never wakes a network share or hydrates OneDrive
   files.

SSD endurance is consumed by writes, not reads, and this cache is a few
kilobytes. For HDDs the win is avoiding repeated seek-heavy walks.
"""

from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path
from typing import Optional


def cache_file() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get(
            "LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return base / "Acetic" / "index.json"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "Acetic" / "index.json"
    base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return base / "acetic" / "index.json"


def target_signature(target: Path) -> Optional[list]:
    """Cheap change detector: mtimes of the folder and its top entries.

    Cargo rewrites files under debug/ and release/ on every build, which
    updates those directory mtimes. If nothing changed, the cached size
    is still exact for practical purposes and the walk is skipped.
    """
    try:
        signature = [[".", target.stat().st_mtime_ns]]
        with os.scandir(target) as entries:
            for entry in sorted(entries, key=lambda e: e.name):
                try:
                    signature.append(
                        [entry.name, entry.stat(follow_symlinks=False).st_mtime_ns])
                except OSError:
                    return None
        return signature
    except OSError:
        return None


class TargetCache:
    """Thread-safe JSON cache mapping target path to its last measurement."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or cache_file()
        self._lock = threading.Lock()
        self.hits = 0
        self._data: dict = {}
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                self._data = loaded
        except (OSError, ValueError):
            self._data = {}

    def get(self, target: Path, signature: list) -> Optional[dict]:
        with self._lock:
            entry = self._data.get(str(target))
        if entry and entry.get("signature") == signature:
            with self._lock:
                self.hits += 1
            return entry
        return None

    def put(self, target: Path, signature: list, measurement: dict) -> None:
        with self._lock:
            self._data[str(target)] = {"signature": signature, **measurement}

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            with self._lock:
                payload = json.dumps(self._data)
            tmp.write_text(payload, encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass  # A cache that cannot be written only costs speed.
