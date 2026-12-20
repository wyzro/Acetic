"""Move a folder to the operating system trash, standard library only."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path


def move_to_trash(path: Path) -> bool:
    if sys.platform == "win32":
        return _windows_trash(path)
    if sys.platform == "darwin":
        return _macos_trash(path)
    return _freedesktop_trash(path)


def _unique_destination(directory: Path, name: str) -> Path:
    candidate = directory / name
    counter = 1
    while candidate.exists():
        candidate = directory / f"{name} {counter}"
        counter += 1
    return candidate


def _freedesktop_trash(path: Path) -> bool:
    # Freedesktop Trash specification: files/ plus info/*.trashinfo.
    data_home = Path(os.environ.get(
        "XDG_DATA_HOME", Path.home() / ".local" / "share"))
    trash = data_home / "Trash"
    files_dir = trash / "files"
    info_dir = trash / "info"
    files_dir.mkdir(parents=True, exist_ok=True)
    info_dir.mkdir(parents=True, exist_ok=True)
    destination = _unique_destination(files_dir, path.name)
    info = info_dir / f"{destination.name}.trashinfo"
    info.write_text(
        "[Trash Info]\n"
        f"Path={urllib.parse.quote(str(path.resolve()))}\n"
        f"DeletionDate={time.strftime('%Y-%m-%dT%H:%M:%S')}\n",
        encoding="utf-8",
    )
    try:
        shutil.move(str(path), str(destination))
    except OSError:
        info.unlink(missing_ok=True)
        return False
    return True


def _macos_trash(path: Path) -> bool:
    # Finder delete keeps the item restorable from the Trash.
    script = (
        'tell application "Finder" to delete '
        f'(POSIX file "{path.resolve()}") as alias'
    )
    result = subprocess.run(
        ["osascript", "-e", script], capture_output=True, text=True)
    if result.returncode == 0 and not path.exists():
        return True
    trash = Path.home() / ".Trash"
    trash.mkdir(exist_ok=True)
    try:
        shutil.move(str(path), str(_unique_destination(trash, path.name)))
    except OSError:
        return False
    return True


def _windows_trash(path: Path) -> bool:
    # SHFileOperation with FOF_ALLOWUNDO sends to the Recycle Bin.
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("wFunc", wintypes.UINT),
            ("pFrom", wintypes.LPCWSTR),
            ("pTo", wintypes.LPCWSTR),
            ("fFlags", ctypes.c_ushort),
            ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", ctypes.c_void_p),
            ("lpszProgressTitle", wintypes.LPCWSTR),
        ]

    FO_DELETE = 0x0003
    FOF_ALLOWUNDO = 0x0040
    FOF_NOCONFIRMATION = 0x0010
    FOF_SILENT = 0x0004
    operation = SHFILEOPSTRUCTW()
    operation.wFunc = FO_DELETE
    # pFrom must be double null terminated.
    operation.pFrom = str(path.resolve()) + "\0\0"
    operation.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT
    result = ctypes.windll.shell32.SHFileOperationW(  # type: ignore[attr-defined]
        ctypes.byref(operation))
    return result == 0 and not path.exists()
