# Changelog

## Unreleased

- README restructured to the documentation standard: one dashboard
  screenshot, live build and release badges, download before features,
  redundant scanning screenshot removed.
- Added the MIT license.

## 0.3.1 - 2026-12-21

- Fixed blurry low-resolution rendering on scaled Windows displays. The
  executable now embeds a PerMonitorV2 DPI awareness manifest, declares
  awareness before Tk loads, matches Tk scaling to the physical display
  DPI, and uses Segoe UI on Windows.
- Added dashboard and scanning screenshots to the README.

## 0.3.0 - 2026-12-21

- Auto-detect all local drives on launch and find every Cargo project,
  workspace, orphan target folder, and stray `.cargo` / `.rustup` folder.
- Disk-safe scanning: metadata only, persistent index cache so unchanged
  targets are never re-walked, system, cloud-placeholder, and reparse
  folders skipped, no administrator rights.
- Dashboard with storage split chart and largest-target bars, animated
  loading overlay, count-up statistics, compact DPI-aware UI, menu,
  keyboard shortcuts, persisted settings, and an app icon.

## 0.2.0 - 2026-12-21

- Rewritten in Python with a Tkinter GUI. Zero third-party dependencies.
- Safety-gated target cleaning with operating system trash support and a
  headless CLI sharing the scanner core.
