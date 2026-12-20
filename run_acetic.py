"""Single-file executable entry point.

PyInstaller runs this as a top-level script, so imports here are absolute.
The package entry point, python -m acetic, stays in acetic/__main__.py.
"""

import sys


def _enable_dpi_awareness() -> None:
    """Declare per-monitor DPI awareness before Tk loads.

    The exe manifest declares it too. Both together stop Windows from
    rendering the window at 96 DPI and bitmap-stretching it, which is
    the blurry low-resolution look on scaled displays.
    """
    if sys.platform != "win32":
        return
    import ctypes

    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(-4)  # type: ignore[attr-defined]
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # type: ignore[attr-defined]
        except Exception:
            pass


_enable_dpi_awareness()

if "--cli" in sys.argv:
    sys.argv.remove("--cli")
    from acetic.cli import main
else:
    from acetic.gui import main

raise SystemExit(main())
