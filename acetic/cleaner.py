"""Remove target folders, but only through the safety gate."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .scanner import measure_dir, validate_clean_target


@dataclass
class CleanResult:
    project_path: Path
    target_path: Path
    ok: bool
    bytes: int
    error: Optional[str]


def clean_targets(
    requests: list[tuple[Path, Path]],
    mode: str = "trash",
    trash_item: Optional[Callable[[Path], bool]] = None,
) -> list[CleanResult]:
    """mode is "trash" or "permanent".

    Trash needs a platform trash function, supplied by the GUI.
    Space in trash mode returns only after the trash is emptied.
    """
    results: list[CleanResult] = []
    seen: set[Path] = set()
    for project_path, target_path in requests:
        if target_path in seen:
            continue
        seen.add(target_path)
        try:
            failed = [c for c in validate_clean_target(project_path, target_path)
                      if not c.ok]
            if failed:
                raise ValueError(
                    "Refused: " + "; ".join(c.label for c in failed))
            size, _, _, _ = measure_dir(target_path)
            if mode == "trash":
                if trash_item is None or not trash_item(target_path):
                    raise OSError("Could not move target to trash")
            elif mode == "permanent":
                shutil.rmtree(target_path)
            else:
                raise ValueError(f"Unknown clean mode: {mode}")
            results.append(CleanResult(project_path, target_path, True, size, None))
        except (OSError, ValueError) as error:
            results.append(
                CleanResult(project_path, target_path, False, 0, str(error)))
    return results
