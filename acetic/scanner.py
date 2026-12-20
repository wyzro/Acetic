"""Find Cargo projects and measure what their target folders cost.

Pure standard library. No GUI imports, so the CLI and tests share this core.
"""

from __future__ import annotations

import os
import sys
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .index_cache import TargetCache, target_signature

# Folders that never hold a first-party Cargo project worth reporting.
# Skipping them keeps a home-directory scan fast and honest.
SKIP_DIRS = {
    # Version control and package caches: huge, never first-party projects.
    "node_modules", ".git", ".hg", ".svn", ".cache", ".npm", ".pnpm-store",
    ".yarn", ".gradle", ".m2", ".nuget", ".vscode", ".idea", ".local",
    ".config", "__pycache__", ".venv", "venv",
    # Operating system folders. Scanning them is slow and pointless, and
    # on HDDs it is exactly the seek-heavy walk worth avoiding.
    "Windows", "Program Files", "Program Files (x86)", "ProgramData",
    "$Recycle.Bin", "System Volume Information", "Recovery", "PerfLogs",
    "Library", "AppData", "proc", "sys", "dev", "run", "snap",
}
MAX_DEPTH = 10

# Windows file attributes that mark cloud placeholders and reparse points.
# Entering them can hydrate OneDrive files or wander onto a network share.
_WIN_SKIP_ATTRS = 0x00000400 | 0x00001000 | 0x00400000  # reparse|offline|recall


@dataclass
class Breakdown:
    name: str
    bytes: int
    files: int


@dataclass
class SafetyCheck:
    label: str
    ok: bool
    detail: str


@dataclass
class RustProject:
    name: str
    version: Optional[str]
    edition: Optional[str]
    kind: str  # package | workspace | workspace-package
    member_count: int
    project_path: Path
    target_path: Optional[Path]
    target_source: str  # default | config | env | none
    target_bytes: int
    target_files: int
    breakdown: list[Breakdown]
    last_build_at: Optional[float]
    stale_days: Optional[int]
    has_cargo_lock: bool
    safety: list[SafetyCheck] = field(default_factory=list)

    @property
    def cleanable(self) -> bool:
        return self.target_path is not None and all(c.ok for c in self.safety)


@dataclass
class CargoHomeInfo:
    cargo_home: Path
    rustup_home: Path
    cargo_bytes: int
    rustup_bytes: int
    parts: list[Breakdown]
    toolchains: list[str]


@dataclass
class ScanResult:
    roots: list[Path]
    projects: list[RustProject]
    cargo_home: CargoHomeInfo
    scanned_dirs: int
    duration_s: float
    errors: list[str]
    cached_targets: int = 0
    measured_targets: int = 0


def format_bytes(num: int) -> str:
    if num < 1024:
        return f"{num} B"
    value = float(num)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if value >= 100 else f"{value:.1f} {unit}"
    return f"{num} B"


def measure_dir(root: Path) -> tuple[int, int, Optional[float], list[Breakdown]]:
    """Size a directory without following symlinks. Links can point anywhere."""
    parts: dict[str, Breakdown] = {}
    total = 0
    files = 0
    newest: Optional[float] = None
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    stack.append(Path(entry.path))
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                stat = entry.stat(follow_symlinks=False)
            except OSError:
                continue  # Removed mid-scan, normal during a build.
            total += stat.st_size
            files += 1
            newest = stat.st_mtime if newest is None else max(newest, stat.st_mtime)
            top = Path(entry.path).relative_to(root).parts[0]
            part = parts.setdefault(top, Breakdown(top, 0, 0))
            part.bytes += stat.st_size
            part.files += 1
    breakdown = sorted(parts.values(), key=lambda p: -p.bytes)
    return total, files, newest, breakdown


def _load_toml(path: Path) -> dict:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def configured_target_dir(project_path: Path) -> Optional[Path]:
    """Read build.target-dir from .cargo/config.toml, walking up like Cargo."""
    current = project_path
    for _ in range(6):
        for name in ("config.toml", "config"):
            data = _load_toml(current / ".cargo" / name)
            target = data.get("build", {}).get("target-dir")
            if isinstance(target, str) and target:
                path = Path(target)
                return path if path.is_absolute() else (current / path).resolve()
        if current.parent == current:
            break
        current = current.parent
    return None


def validate_clean_target(project_path: Path, target_path: Path) -> list[SafetyCheck]:
    """The safety gate for deletion. Re-run immediately before any removal."""
    project = project_path.resolve()
    target = target_path.resolve()
    home = Path.home().resolve()
    checks = [
        SafetyCheck(
            "Cargo.toml sits beside the target",
            (project / "Cargo.toml").is_file(),
            str(project / "Cargo.toml"),
        )
    ]
    configured = configured_target_dir(project)
    is_default = target == project / "target"
    is_configured = configured is not None and configured == target
    checks.append(SafetyCheck(
        "Target is the project target or its configured target-dir",
        is_default or is_configured,
        "default target directory" if is_default
        else "from .cargo/config.toml" if is_configured
        else "does not match this project",
    ))
    checks.append(SafetyCheck(
        "Target is a real directory, not a link",
        target_path.is_dir() and not target_path.is_symlink(),
        "symbolic link, refused" if target_path.is_symlink() else str(target),
    ))
    checks.append(SafetyCheck(
        "Target is not a system or home directory",
        target != Path(target.anchor) and target != home and len(target.parts) > 2,
        str(target),
    ))
    checks.append(SafetyCheck(
        "No Cargo build lock is present",
        not (target / ".cargo-lock").exists(),
        "stop running builds before cleaning",
    ))
    return checks


def measure_target(
    target: Path, cache: Optional[TargetCache]
) -> tuple[int, int, Optional[float], list[Breakdown], bool]:
    """Measure a target folder, reusing the index cache when unchanged."""
    signature = target_signature(target) if cache is not None else None
    if cache is not None and signature is not None:
        hit = cache.get(target, signature)
        if hit is not None:
            return (
                hit["bytes"], hit["files"], hit["newest"],
                [Breakdown(**part) for part in hit["breakdown"]], True,
            )
    size, files, newest, breakdown = measure_dir(target)
    if cache is not None and signature is not None:
        cache.put(target, signature, {
            "bytes": size, "files": files, "newest": newest,
            "breakdown": [vars(part) for part in breakdown],
        })
    return size, files, newest, breakdown, False


def _inspect_project(
    project_path: Path, cache: Optional[TargetCache] = None
) -> RustProject:
    manifest = _load_toml(project_path / "Cargo.toml")
    package = manifest.get("package", {})
    workspace = manifest.get("workspace", {})
    name = package.get("name") or project_path.name
    if workspace and package:
        kind = "workspace-package"
    elif workspace:
        kind = "workspace"
    else:
        kind = "package"
    members = workspace.get("members", [])
    member_count = len(members) if isinstance(members, list) else 0

    configured = configured_target_dir(project_path)
    env_target = os.environ.get("CARGO_TARGET_DIR")
    if configured is not None:
        target_path, source = configured, "config"
    elif env_target:
        raw = Path(env_target)
        target_path = raw if raw.is_absolute() else (project_path / raw).resolve()
        source = "env"
    else:
        target_path, source = project_path / "target", "default"

    if target_path.is_dir() and not target_path.is_symlink():
        size, files, newest, breakdown, _ = measure_target(target_path, cache)
        safety = validate_clean_target(project_path, target_path)
    else:
        target_path, source = None, "none"
        size, files, newest, breakdown, safety = 0, 0, None, [], []

    stale = None
    if newest is not None:
        stale = max(0, int((time.time() - newest) // 86_400))

    return RustProject(
        name=str(name),
        version=package.get("version"),
        edition=package.get("edition") or workspace.get("package", {}).get("edition"),
        kind=kind,
        member_count=member_count,
        project_path=project_path,
        target_path=target_path,
        target_source=source,
        target_bytes=size,
        target_files=files,
        breakdown=breakdown[:8],
        last_build_at=newest,
        stale_days=stale,
        has_cargo_lock=(project_path / "Cargo.lock").is_file(),
        safety=safety,
    )


def cargo_home_info(extra: Optional[list[Path]] = None) -> CargoHomeInfo:
    """Read-only view of the global Rust footprint. Never cleaned automatically."""
    cargo_home = Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo"))
    rustup_home = Path(os.environ.get("RUSTUP_HOME", Path.home() / ".rustup"))
    parts: list[Breakdown] = []
    cargo_bytes = 0
    for name in ("registry", "git", "bin"):
        size, files, _, _ = measure_dir(cargo_home / name)
        if size:
            parts.append(Breakdown(f".cargo/{name}", size, files))
            cargo_bytes += size
    rustup_bytes, rustup_files, _, _ = measure_dir(rustup_home)
    if rustup_bytes:
        parts.append(Breakdown(".rustup", rustup_bytes, rustup_files))
    for found in extra or []:
        if found in (cargo_home, rustup_home):
            continue
        size, files, _, _ = measure_dir(found)
        if size:
            parts.append(Breakdown(str(found), size, files))
            cargo_bytes += size
    toolchains_dir = rustup_home / "toolchains"
    toolchains = sorted(p.name for p in toolchains_dir.iterdir()) \
        if toolchains_dir.is_dir() else []
    return CargoHomeInfo(
        cargo_home, rustup_home, cargo_bytes, rustup_bytes,
        sorted(parts, key=lambda p: -p.bytes), toolchains,
    )


def all_drives() -> list[Path]:
    """Every local drive worth auto-detecting Rust storage on.

    Fixed and removable drives only. Network shares and optical drives
    are excluded: scanning them is slow, can wake sleeping hardware,
    and Rust projects do not live there.
    """
    if sys.platform == "win32":
        import ctypes
        import string

        drives = []
        mask = ctypes.windll.kernel32.GetLogicalDrives()  # type: ignore[attr-defined]
        for index, letter in enumerate(string.ascii_uppercase):
            if not mask & (1 << index):
                continue
            root = f"{letter}:\\"
            drive_type = ctypes.windll.kernel32.GetDriveTypeW(root)  # type: ignore[attr-defined]
            if drive_type in (2, 3):  # removable, fixed
                drives.append(Path(root))
        return drives or [Path.home()]
    if sys.platform == "darwin":
        roots = [Path("/Users")]
        volumes = Path("/Volumes")
        if volumes.is_dir():
            roots += [v for v in sorted(volumes.iterdir()) if v.is_dir()]
        return [r for r in roots if r.is_dir()] or [Path.home()]
    roots = [Path("/home")]
    for mount_parent in (Path("/mnt"), Path("/media")):
        if mount_parent.is_dir():
            roots += [m for m in sorted(mount_parent.iterdir()) if m.is_dir()]
    roots += [Path("/opt"), Path("/srv")]
    existing = [r for r in roots if r.is_dir()]
    return existing or [Path.home()]


def default_roots() -> list[Path]:
    return all_drives()


def _is_orphan_target(path: Path) -> bool:
    """A target folder whose Cargo.toml is gone, identified by Cargo markers."""
    return (
        (path / "CACHEDIR.TAG").is_file()
        or (path / ".fingerprint").is_dir()
        or (path / "debug" / ".fingerprint").is_dir()
    )


def _entry_is_skippable(entry: os.DirEntry) -> bool:
    try:
        if entry.is_symlink():
            return True
        is_junction = getattr(entry, "is_junction", None)
        if is_junction is not None and is_junction():
            return True
        attrs = getattr(entry.stat(follow_symlinks=False),
                        "st_file_attributes", 0)
        return bool(attrs & _WIN_SKIP_ATTRS)
    except OSError:
        return True


def scan_roots(
    roots: list[Path],
    on_progress: Optional[Callable[[int, int], None]] = None,
    is_cancelled: Optional[Callable[[], bool]] = None,
    use_cache: bool = True,
) -> ScanResult:
    """Discover every Rust project under roots, WizTree style.

    Discovery enumerates directory names only and never descends into
    target, node_modules, .git, system, cloud-placeholder, or reparse
    directories. Measuring reuses the index cache for unchanged targets.
    File contents are never read.
    """
    started = time.time()
    cache = TargetCache() if use_cache else None
    project_paths: set[Path] = set()
    orphan_targets: set[Path] = set()
    cargo_dirs: set[Path] = set()
    errors: list[str] = []
    scanned = 0

    for root in roots:
        queue: list[tuple[Path, int]] = [(root.resolve(), 0)]
        while queue:
            if is_cancelled and is_cancelled():
                break
            current, depth = queue.pop(0)
            scanned += 1
            try:
                entries = list(os.scandir(current))
            except OSError as error:
                errors.append(f"{current}: {error.strerror or error}")
                continue
            has_manifest = any(
                e.name == "Cargo.toml" and e.is_file() for e in entries)
            if has_manifest:
                project_paths.add(current)
            if depth >= MAX_DEPTH:
                continue
            for entry in entries:
                try:
                    if not entry.is_dir(follow_symlinks=False):
                        continue
                except OSError:
                    continue
                path = Path(entry.path)
                if entry.name == "target":
                    if not has_manifest and _is_orphan_target(path):
                        orphan_targets.add(path)
                    continue
                if entry.name in (".cargo", ".rustup"):
                    cargo_dirs.add(path)
                    continue
                if entry.name in SKIP_DIRS or _entry_is_skippable(entry):
                    continue
                queue.append((path, depth + 1))
            if on_progress and scanned % 200 == 0:
                on_progress(len(project_paths), scanned)

    # Shallowest first, so a shared workspace target is counted once,
    # under its root, never double counted under members.
    ordered = sorted(project_paths, key=lambda p: len(str(p)))
    if is_cancelled and is_cancelled():
        ordered = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        projects = list(pool.map(
            lambda path: _inspect_project(path, cache), ordered))

    cached = 0
    seen_targets: set[Path] = set()
    for project in projects:
        if project.target_path is not None:
            if project.target_path in seen_targets:
                project.target_bytes = 0
                project.target_files = 0
                project.breakdown = []
                project.safety = [SafetyCheck(
                    "Shared target counted under its workspace root",
                    False, str(project.target_path),
                )]
            else:
                seen_targets.add(project.target_path)

    for orphan in sorted(orphan_targets):
        if orphan in seen_targets:
            continue
        size, files, newest, breakdown, _ = measure_target(orphan, cache)
        stale = None
        if newest is not None:
            stale = max(0, int((time.time() - newest) // 86_400))
        projects.append(RustProject(
            name=f"{orphan.parent.name} (orphan target)",
            version=None, edition=None, kind="orphan-target",
            member_count=0, project_path=orphan.parent,
            target_path=orphan, target_source="default",
            target_bytes=size, target_files=files,
            breakdown=breakdown[:8], last_build_at=newest,
            stale_days=stale, has_cargo_lock=False,
            safety=[SafetyCheck(
                "No Cargo.toml beside this target, manual review only",
                False, str(orphan))],
        ))

    if cache is not None:
        # A target counts as cached when its signature was already indexed
        # before this scan. Recompute cheaply from the saved index size is
        # misleading, so track hits during measuring instead.
        cached = cache.hits
        cache.save()

    projects.sort(key=lambda p: -p.target_bytes)
    return ScanResult(
        roots=roots, projects=projects,
        cargo_home=cargo_home_info(sorted(cargo_dirs)),
        scanned_dirs=scanned, duration_s=time.time() - started,
        errors=errors[:20],
        cached_targets=cached,
        measured_targets=max(0, len(seen_targets) + len(orphan_targets) - cached),
    )
