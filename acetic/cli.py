"""Headless entry point. Same core as the GUI, same numbers."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from .cleaner import clean_targets
from .scanner import all_drives, format_bytes, scan_roots


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="acetic-cli",
        description="Report Rust target folder usage, optionally clean stale ones.",
    )
    parser.add_argument("roots", nargs="*", type=Path,
                        help="folders to scan (default: all local drives)")
    parser.add_argument("--json", action="store_true", help="print JSON report")
    parser.add_argument("--clean", action="store_true",
                        help="permanently remove stale targets that pass the safety gate")
    parser.add_argument("--stale", type=int, default=30,
                        help="minimum days since last build for --clean (default 30)")
    parser.add_argument("--dry-run", action="store_true",
                        help="with --clean, only list what would be removed")
    args = parser.parse_args(argv)

    result = scan_roots(args.roots or all_drives())
    if args.json and not args.clean:
        print(json.dumps(asdict(result), indent=2, default=str))
        return 0

    total = sum(p.target_bytes for p in result.projects)
    print(f"{len(result.projects)} Rust projects, {format_bytes(total)} in "
          f"target folders, scanned {result.scanned_dirs} directories in "
          f"{result.duration_s:.1f}s")
    for project in result.projects:
        age = "never built" if project.stale_days is None \
            else f"{project.stale_days}d old"
        print(f"{format_bytes(project.target_bytes):>9}  {project.name:<24} "
              f"{project.kind:<17} {age:<12} {project.project_path}")
    if result.cached_targets:
        print(f"Index cache: {result.cached_targets} targets unchanged, "
              "not re-walked")
    print(f"Global: .cargo {format_bytes(result.cargo_home.cargo_bytes)}, "
          f".rustup {format_bytes(result.cargo_home.rustup_bytes)} "
          "(read only, never auto cleaned)")

    if not args.clean:
        return 0
    candidates = [p for p in result.projects
                  if p.cleanable and p.stale_days is not None
                  and p.stale_days >= args.stale]
    reclaim = sum(p.target_bytes for p in candidates)
    print(f"\n{len(candidates)} targets stale for {args.stale}+ days, "
          f"{format_bytes(reclaim)} reclaimable")
    if args.dry_run:
        for project in candidates:
            print(f"would remove {project.target_path}")
        return 0
    results = clean_targets(
        [(p.project_path, p.target_path) for p in candidates  # type: ignore[misc]
         if p.target_path is not None],
        mode="permanent",
    )
    failed = 0
    for item in results:
        if item.ok:
            print(f"removed {format_bytes(item.bytes)}  {item.target_path}")
        else:
            failed += 1
            print(f"failed {item.target_path}: {item.error}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
