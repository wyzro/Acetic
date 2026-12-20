# Acetic

Find all Rust storage on your computer and clean `target` folders safely.

[![Build](https://github.com/wyzro/Acetic/actions/workflows/build.yml/badge.svg)](https://github.com/wyzro/Acetic/actions/workflows/build.yml)
[![Latest release](https://img.shields.io/github/v/release/wyzro/Acetic)](https://github.com/wyzro/Acetic/releases/latest)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](https://www.python.org/downloads/)

Rust build output is the silent disk eater. One workspace can hold several
gigabytes in `target/debug` alone, and old projects keep theirs forever.
Acetic is for Rust developers who want that space back without hunting
through folders or deleting the wrong thing. It auto-detects every local
drive, ranks what it finds by size and last build age, and removes only
what passes a strict safety gate.

<img src="screenshots/acetic.png" alt="Acetic dashboard showing Rust storage statistics, a storage split chart, and projects ranked by target size" width="900">

## Download

Download the executable for your operating system from the
[latest release](https://github.com/wyzro/Acetic/releases/latest). No
installer, no Python, no administrator rights.

| Platform | File |
| --- | --- |
| Windows x86-64 | `Acetic.exe` |
| Linux x86-64 | `Acetic-linux-x86_64` |
| macOS | `Acetic-macos.zip` |

On Windows, SmartScreen may warn because the executable is unsigned.
Choose **More info**, then **Run anyway**.

## Quick start

1. Launch Acetic. It scans all local drives automatically.
2. Review the dashboard and the ranked project table. Projects untouched
   for 90 days or more are highlighted as stale.
3. Click a project to see its `debug` / `release` / `doc` breakdown and
   its safety gate results.
4. Check the projects to clean, or use **Select stale** with an age
   threshold.
5. Keep **Move to trash** (default, recoverable) or choose
   **Delete permanently**, then **Clean selected** and confirm the list.

Shortcuts: `Ctrl+D` auto-detect all drives, `Ctrl+R` rescan, `Esc`
cancel a running scan.

## What it finds

- Cargo projects and workspaces, ranked by target size and last build age.
- Orphan `target` folders whose project is gone. Reported, never cleaned.
- Every `.cargo` and `.rustup` folder on the machine, as read-only
  information. Registry caches and toolchains are never auto-cleaned.
- A dashboard with a storage split chart, largest-target bars, and
  statistic cards for projects found, target size, stale reclaimable
  space, and the global Rust footprint.

## Disk safety

Scanning is metadata only. File contents are never opened, so sizes and
dates come from directory entries, the filesystem index. Results are
kept in a persistent index cache keyed to the modification times Cargo
updates on every build, so an unchanged target is never re-walked and
repeat scans touch almost no disk. System folders, package caches,
cloud-placeholder files such as OneDrive, reparse points and junctions,
and network and optical drives are never entered.

SSD endurance is consumed by writes, not reads. Acetic writes only a few
kilobytes of cache and settings. For HDDs, the cache avoids repeated
seek-heavy walks, and discovery never descends into `target`,
`node_modules`, or `.git` internals. Unlike tools that read the NTFS
Master File Table directly, Acetic needs no administrator rights and
works the same on every filesystem.

## Cleaning safety

Every removal must pass all five checks, and the gate runs again
immediately before anything is deleted:

1. `Cargo.toml` sits beside the target.
2. The path is the project `target`, or the `target-dir` configured in
   `.cargo/config.toml`.
3. The target is a real directory, never a symbolic link or junction.
4. System and home directories are refused.
5. No `.cargo-lock` is present, so a running build is never deleted
   under Cargo.

Shared workspace targets are counted once, under the workspace root.
Trash mode uses the operating system trash: Recycle Bin on Windows,
Trash on macOS, freedesktop trash on Linux. Space returns after the
trash is emptied. Source code is never touched, and the next
`cargo build` recreates everything removed.

## Command line

The CLI shares the scanner core with the GUI, so the numbers match.

```sh
python -m acetic --cli                          # all local drives
python -m acetic --cli ~/projects               # specific folders
python -m acetic --cli ~/projects --json        # JSON report
python -m acetic --cli --clean --stale 30 --dry-run
python -m acetic --cli --clean --stale 30
```

| Option | Meaning |
| --- | --- |
| `roots` | Folders to scan. Defaults to all local drives. |
| `--json` | Print the full report as JSON. |
| `--clean` | Permanently remove stale targets that pass the safety gate. |
| `--stale DAYS` | Minimum days since last build for `--clean`. Default 30. |
| `--dry-run` | With `--clean`, list what would be removed and stop. |

> [!WARNING]
> CLI cleaning is permanent. Run with `--dry-run` first and review the
> list before deleting anything.

## Development

Acetic is Python 3.11 or newer, standard library only, with a
Tkinter/ttk interface. Zero third-party dependencies, so it runs
anywhere Python does and packages to a single file of about 12 MB.

```sh
git clone https://github.com/wyzro/Acetic.git
cd Acetic
python -m acetic
python -m unittest discover -s tests -v
```

On Linux, install Tk first if your distribution splits it out:
`sudo apt install python3-tk`.

Build a single-file executable with PyInstaller, on each target
operating system:

```sh
pip install pyinstaller
pyinstaller --onefile --windowed --name Acetic run_acetic.py
```

On Windows, add `--icon acetic.ico --manifest acetic.manifest`. The
manifest declares per-monitor DPI awareness, which keeps the window
sharp on scaled displays. Pushing a `v*` tag lets the included GitHub
Actions workflow produce Windows, macOS, and Linux artifacts.

## Support

Report bugs and request features in
[GitHub Issues](https://github.com/wyzro/Acetic/issues).

## Changelog

See [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE)
