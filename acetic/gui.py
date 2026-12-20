"""Acetic desktop GUI: Tkinter/ttk, part of every standard Python install.

Classic professional desktop tool, brought alive with a dashboard,
animated loading, live statistics, and charts drawn on a plain canvas.
No third-party dependency, no bundled browser, no web view.
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from dataclasses import asdict
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import __version__
from .cleaner import clean_targets
from .index_cache import cache_file
from .scanner import (
    RustProject, ScanResult, all_drives, default_roots, format_bytes,
    scan_roots,
)
from .trash import move_to_trash

CHECKED = "\u2611"
UNCHECKED = "\u2610"
COLUMNS = ("check", "name", "kind", "size", "share", "age", "files", "path")
HEADINGS = {
    "check": "", "name": "Project", "kind": "Kind", "size": "Target size",
    "share": "Share", "age": "Last build", "files": "Files", "path": "Path",
}
WIDTHS = {"check": 30, "name": 150, "kind": 108, "size": 85, "share": 82,
          "age": 76, "files": 56, "path": 190}

UI_FONT = ("Segoe UI" if sys.platform == "win32"
           else "Helvetica Neue" if sys.platform == "darwin"
           else "DejaVu Sans")
MONO_FONT = ("Consolas" if sys.platform == "win32"
             else "Menlo" if sys.platform == "darwin"
             else "DejaVu Sans Mono")
ACCENT = "#c2410c"       # rust
ACCENT_DARK = "#9a3412"
STALE = "#b45309"
OK = "#15803d"
INK = "#1f2937"
MUTED = "#6b7280"
CARD = "#ffffff"
BG = "#f3f4f6"
LINE = "#d1d5db"


def enable_dpi_awareness() -> None:
    """Stop Windows bitmap-stretching the window at 125/150 percent scaling.

    Without this, Tk apps render at 96 DPI and Windows zooms the result,
    which looks blurry and oversized on low-resolution displays.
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


class AceticApp(tk.Tk):
    def __init__(self) -> None:
        enable_dpi_awareness()
        super().__init__()
        # Match Tk point scaling to the physical display DPI so text is
        # rendered at native resolution instead of stretched.
        try:
            dpi = self.winfo_fpixels("1i")
            self.tk.call("tk", "scaling", max(1.0, min(2.5, dpi / 72.0)))
        except tk.TclError:
            pass
        self.title(f"Acetic {__version__} - Rust Storage")
        width = min(1100, self.winfo_screenwidth() - 40)
        height = min(720, self.winfo_screenheight() - 80)
        self.geometry(f"{width}x{height}")
        self.minsize(820, 520)
        self.configure(bg=BG)
        self.result: ScanResult | None = None
        self.projects_by_iid: dict[str, RustProject] = {}
        self.checked: set[str] = set()
        self.cancelled = threading.Event()
        self.events: queue.Queue = queue.Queue()
        self._sort_state: dict[str, bool] = {}
        self._hover_iid: str | None = None
        self._spinner_angle = 0
        self._spinning = False
        self.settings = self._load_settings()
        self._build_ui()
        self._build_menu()
        roots = self.settings.get("roots") or [str(r) for r in default_roots()]
        for root in roots:
            self.root_list.insert(tk.END, root)
        self.mode_var.set(self.settings.get("mode", "trash"))
        self.stale_var.set(self.settings.get("stale", "Stale 30d+"))
        self._status("Auto-detecting Rust storage on all local drives. "
                     "Metadata only, unchanged targets are not re-walked.")
        self.after(100, self._poll_events)
        self._auto_scan_id = self.after(400, self._start_scan)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ----- settings ---------------------------------------------------
    def _settings_path(self) -> Path:
        return cache_file().parent / "settings.json"

    def _load_settings(self) -> dict:
        try:
            data = json.loads(self._settings_path().read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_settings(self) -> None:
        try:
            path = self._settings_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({
                "roots": list(self.root_list.get(0, tk.END)),
                "mode": self.mode_var.get(),
                "stale": self.stale_var.get(),
                "dashboard": self.dashboard_var.get(),
                "detail": self.detail_var.get(),
            }, indent=2), encoding="utf-8")
        except OSError:
            pass

    def _on_close(self) -> None:
        self._save_settings()
        self.destroy()

    # ----- layout -----------------------------------------------------
    def _build_ui(self) -> None:
        style = ttk.Style(self)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure(".", background=BG, foreground=INK,
                        font=(UI_FONT, 9))
        style.configure("TFrame", background=BG)
        style.configure("TLabel", background=BG)
        style.configure("TLabelframe", background=CARD, bordercolor=LINE)
        style.configure("TLabelframe.Label", background=BG, foreground=MUTED,
                        font=(UI_FONT, 8, "bold"))
        style.configure("Treeview", rowheight=21, font=(UI_FONT, 9),
                        background=CARD, fieldbackground=CARD)
        style.configure("Treeview.Heading", font=(UI_FONT, 9, "bold"),
                        background="#e5e7eb")
        style.map("Treeview", background=[("selected", "#ffedd5")],
                  foreground=[("selected", INK)])
        style.configure("Stat.TLabel", font=(UI_FONT, 15, "bold"),
                        background=CARD)
        style.configure("Sub.TLabel", font=(UI_FONT, 8),
                        foreground=MUTED, background=CARD)
        style.configure("Title.TLabel", font=(UI_FONT, 13, "bold"))
        style.configure("Accent.TButton", background=ACCENT,
                        foreground="white", font=(UI_FONT, 9, "bold"),
                        padding=(10, 5))
        style.map("Accent.TButton",
                  background=[("active", ACCENT_DARK), ("disabled", "#d6d3d1")])
        style.configure("TButton", padding=(8, 4))
        style.map("TButton", background=[("active", "#e5e7eb")])
        style.configure("Horizontal.TProgressbar", background=ACCENT)

        self.status_label = ttk.Label(self, relief=tk.SUNKEN, anchor=tk.W,
                                      padding=(8, 3))
        self.status_label.pack(fill=tk.X, side=tk.BOTTOM)
        self.progress = ttk.Progressbar(self, mode="indeterminate")

        main = ttk.Frame(self, padding=8)
        main.pack(fill=tk.BOTH, expand=True)

        header = ttk.Frame(main)
        header.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(header, text="ACETIC", style="Title.TLabel").pack(side=tk.LEFT)
        ttk.Label(header, text="  Rust storage, detected everywhere, cleaned safely",
                  foreground=MUTED).pack(side=tk.LEFT)
        self.cancel_button = ttk.Button(header, text="Cancel",
                                        command=self.cancelled.set,
                                        state=tk.DISABLED)
        self.cancel_button.pack(side=tk.RIGHT, padx=2)
        self.scan_button = ttk.Button(header, text="Scan",
                                      command=self._start_scan)
        self.scan_button.pack(side=tk.RIGHT, padx=2)
        ttk.Button(header, text="Auto detect all drives",
                   style="Accent.TButton",
                   command=self._auto_detect).pack(side=tk.RIGHT, padx=2)

        stats = ttk.Frame(main)
        stats.pack(fill=tk.X, pady=(0, 6))
        self.stat_projects, self.sub_projects = self._stat_box(
            stats, "PROJECTS FOUND", ACCENT)
        self.stat_target, self.sub_target = self._stat_box(
            stats, "IN TARGET FOLDERS", ACCENT)
        self.stat_stale, self.sub_stale = self._stat_box(
            stats, "STALE 30D+ RECLAIMABLE", STALE)
        self.stat_global, self.sub_global = self._stat_box(
            stats, "GLOBAL .CARGO + .RUSTUP", MUTED)

        self.dashboard = ttk.LabelFrame(main, text="DASHBOARD", padding=4)
        self.dashboard.pack(fill=tk.X, pady=(0, 6))
        self.chart = tk.Canvas(self.dashboard, height=118, bg=CARD,
                               highlightthickness=0)
        self.chart.pack(fill=tk.X)
        self.chart.bind("<Configure>", lambda _e: self._draw_charts())
        self._draw_charts()

        roots_frame = ttk.LabelFrame(main, text="SCAN ROOTS", padding=5)
        roots_frame.pack(fill=tk.X, pady=(0, 6))
        self.root_list = tk.Listbox(roots_frame, height=2, font=(UI_FONT, 9),
                                    relief=tk.FLAT, highlightthickness=1,
                                    highlightbackground=LINE)
        self.root_list.pack(side=tk.LEFT, fill=tk.X, expand=True)
        buttons = ttk.Frame(roots_frame)
        buttons.pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(buttons, text="Add folder...",
                   command=self._add_root).grid(row=0, column=0, sticky="ew",
                                                 padx=1, pady=1)
        ttk.Button(buttons, text="Remove",
                   command=self._remove_root).grid(row=0, column=1, sticky="ew",
                                                    padx=1, pady=1)
        ttk.Label(buttons, text="Metadata only. Unchanged targets\nare served from the index cache.",
                  foreground=MUTED, font=(UI_FONT, 8)).grid(
            row=1, column=0, columnspan=2, sticky="w", padx=1, pady=1)

        filter_row = ttk.Frame(main)
        filter_row.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(filter_row, text="Filter:").pack(side=tk.LEFT)
        self.search = ttk.Entry(filter_row)
        self.search.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6)
        self.search.bind("<KeyRelease>", lambda _e: self._apply_filter())
        self.stale_var = tk.StringVar(value="Stale 30d+")
        ttk.Combobox(filter_row, textvariable=self.stale_var, state="readonly",
                     values=["All ages", "Stale 7d+", "Stale 30d+", "Stale 90d+"],
                     width=12).pack(side=tk.LEFT, padx=2)
        ttk.Button(filter_row, text="Select stale",
                   command=self._select_stale).pack(side=tk.LEFT, padx=2)
        ttk.Button(filter_row, text="Export JSON...",
                   command=self._export).pack(side=tk.LEFT, padx=2)

        action = ttk.Frame(main)
        action.pack(fill=tk.X, side=tk.BOTTOM, pady=(6, 0))
        self.selection_label = ttk.Label(action, text="0 selected",
                                         font=(UI_FONT, 9, "bold"))
        self.selection_label.pack(side=tk.LEFT)
        self.mode_var = tk.StringVar(value="trash")
        ttk.Radiobutton(action, text="Move to trash", value="trash",
                        variable=self.mode_var).pack(side=tk.RIGHT, padx=4)
        ttk.Radiobutton(action, text="Delete permanently", value="permanent",
                        variable=self.mode_var).pack(side=tk.RIGHT, padx=4)
        self.clean_button = ttk.Button(action, text="Clean selected",
                                       style="Accent.TButton",
                                       command=self._confirm_clean,
                                       state=tk.DISABLED)
        self.clean_button.pack(side=tk.RIGHT, padx=4)

        pane = ttk.PanedWindow(main, orient=tk.HORIZONTAL)
        pane.pack(fill=tk.BOTH, expand=True)
        self.pane = pane
        table_frame = ttk.Frame(pane)
        self.table_frame = table_frame
        self.table = ttk.Treeview(table_frame, columns=COLUMNS,
                                  show="headings", selectmode="browse")
        for column in COLUMNS:
            self.table.heading(column, text=HEADINGS[column],
                               command=lambda c=column: self._sort_by(c))
            anchor = tk.CENTER if column in (
                "check", "size", "share", "age", "files") else tk.W
            self.table.column(column, width=WIDTHS[column], anchor=anchor,
                              minwidth=28, stretch=column == "path")
        self.table.tag_configure("even", background="#f9fafb")
        self.table.tag_configure("stale", foreground=STALE)
        self.table.tag_configure("orphan", foreground="#b91c1c")
        self.table.tag_configure("hover", background="#fff7ed")
        scrollbar = ttk.Scrollbar(table_frame, orient=tk.VERTICAL,
                                  command=self.table.yview)
        self.table.configure(yscrollcommand=scrollbar.set)
        self.table.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.table.bind("<Button-1>", self._on_table_click)
        self.table.bind("<Motion>", self._on_table_hover)
        self.table.bind("<<TreeviewSelect>>", lambda _e: self._show_detail())
        self.table.bind("<Double-1>", lambda _e: self._open_project())
        pane.add(table_frame, weight=3)

        self.detail_frame = ttk.LabelFrame(pane, text="DETAIL", padding=5)
        self.open_button = ttk.Button(self.detail_frame,
                                      text="Open project folder",
                                      command=self._open_project,
                                      state=tk.DISABLED)
        self.open_button.pack(fill=tk.X, side=tk.BOTTOM, pady=(5, 0))
        self.detail = tk.Text(self.detail_frame, width=40, wrap=tk.WORD,
                              state=tk.DISABLED, font=(MONO_FONT, 9),
                              relief=tk.FLAT, bg=CARD)
        detail_scroll = ttk.Scrollbar(self.detail_frame, orient=tk.VERTICAL,
                                      command=self.detail.yview)
        self.detail.configure(yscrollcommand=detail_scroll.set)
        detail_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.detail.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        pane.add(self.detail_frame, weight=1)
        self.after(50, lambda: self.pane.sashpos(
            0, int(self.winfo_width() * 0.73)))
        self._set_detail("Select a project to see its target breakdown and "
                         "the safety checks that gate cleaning.")

        self._build_loading_overlay(table_frame)
        self.bind_all("<Control-r>", lambda _e: self._start_scan())
        self.bind_all("<Control-d>", lambda _e: self._auto_detect())
        self.bind_all("<Escape>", lambda _e: self.cancelled.set())

    @staticmethod
    def _stat_box(parent: ttk.Frame, title: str, color: str):
        box = ttk.LabelFrame(parent, text=title, padding=5)
        box.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=2)
        accent = tk.Frame(box, height=3, bg=color)
        accent.pack(fill=tk.X, pady=(0, 3))
        value = ttk.Label(box, text="-", style="Stat.TLabel")
        value.pack(anchor=tk.W)
        sub = ttk.Label(box, text="", style="Sub.TLabel")
        sub.pack(anchor=tk.W)
        return value, sub

    def _build_menu(self) -> None:
        menu = tk.Menu(self)
        file_menu = tk.Menu(menu, tearoff=0)
        file_menu.add_command(label="Auto detect all drives  Ctrl+D",
                              command=self._auto_detect)
        file_menu.add_command(label="Scan  Ctrl+R", command=self._start_scan)
        file_menu.add_command(label="Export JSON...", command=self._export)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self._on_close)
        menu.add_cascade(label="File", menu=file_menu)

        view_menu = tk.Menu(menu, tearoff=0)
        self.dashboard_var = tk.BooleanVar(
            value=self.settings.get("dashboard", True))
        self.detail_var = tk.BooleanVar(
            value=self.settings.get("detail", True))
        view_menu.add_checkbutton(label="Dashboard",
                                  variable=self.dashboard_var,
                                  command=self._toggle_dashboard)
        view_menu.add_checkbutton(label="Detail pane",
                                  variable=self.detail_var,
                                  command=self._toggle_detail)
        menu.add_cascade(label="View", menu=view_menu)

        help_menu = tk.Menu(menu, tearoff=0)
        help_menu.add_command(label="Disk safety: how scanning works",
                              command=self._show_safety)
        help_menu.add_command(label="About Acetic", command=self._show_about)
        menu.add_cascade(label="Help", menu=help_menu)
        self.configure(menu=menu)
        self._toggle_dashboard()
        self._toggle_detail()

    def _toggle_dashboard(self) -> None:
        if self.dashboard_var.get():
            self.dashboard.pack(fill=tk.X, pady=(0, 6),
                                after=self.dashboard.master.winfo_children()[1])
        else:
            self.dashboard.pack_forget()

    def _toggle_detail(self) -> None:
        if self.detail_var.get():
            if str(self.detail_frame) not in self.pane.panes():
                self.pane.add(self.detail_frame, weight=1)
        elif str(self.detail_frame) in self.pane.panes():
            self.pane.forget(self.detail_frame)

    # ----- loading overlay and animation ------------------------------
    def _build_loading_overlay(self, parent: ttk.Frame) -> None:
        self.overlay = tk.Frame(parent, bg=CARD, highlightthickness=1,
                                highlightbackground=LINE)
        self.spinner = tk.Canvas(self.overlay, width=54, height=54, bg=CARD,
                                 highlightthickness=0)
        self.spinner.pack(pady=(14, 4))
        self.overlay_label = tk.Label(
            self.overlay, text="Scanning...", bg=CARD, fg=INK,
            font=(UI_FONT, 10, "bold"))
        self.overlay_label.pack()
        self.overlay_sub = tk.Label(
            self.overlay, text="Metadata only. Nothing is deleted by scanning.",
            bg=CARD, fg=MUTED, font=(UI_FONT, 8))
        self.overlay_sub.pack(pady=(0, 14))

    def _show_loading(self, show: bool) -> None:
        if show:
            self.overlay.place(relx=0.5, rely=0.42, anchor=tk.CENTER,
                               width=340)
            self.overlay.lift()
            self._spinning = True
            self._spin()
        else:
            self._spinning = False
            self.overlay.place_forget()

    def _spin(self) -> None:
        if not self._spinning:
            return
        self._spinner_angle = (self._spinner_angle + 14) % 360
        self.spinner.delete("all")
        self.spinner.create_oval(7, 7, 47, 47, outline="#e5e7eb", width=5)
        self.spinner.create_arc(
            7, 7, 47, 47, start=self._spinner_angle, extent=110,
            outline=ACCENT, width=5, style=tk.ARC)
        self.after(40, self._spin)

    def _count_up(self, label: ttk.Label, target: int, formatter) -> None:
        steps = 18

        def tick(step: int) -> None:
            if step > steps:
                label.configure(text=formatter(target))
                return
            eased = 1 - (1 - step / steps) ** 3
            label.configure(text=formatter(int(target * eased)))
            self.after(24, lambda: tick(step + 1))

        tick(0)

    # ----- dashboard charts -------------------------------------------
    def _draw_charts(self) -> None:
        canvas = self.chart
        canvas.delete("all")
        width = max(canvas.winfo_width(), 600)
        height = 118
        if self.result is None or not self.result.projects:
            canvas.create_text(
                width // 2, height // 2,
                text="Dashboard appears after the first scan: "
                     "storage split and largest targets.",
                fill=MUTED, font=(UI_FONT, 9))
            return
        projects = self.result.projects
        total = sum(p.target_bytes for p in projects)
        stale = sum(p.target_bytes for p in projects
                    if p.cleanable and p.stale_days is not None
                    and p.stale_days >= 30)
        global_bytes = (self.result.cargo_home.cargo_bytes
                        + self.result.cargo_home.rustup_bytes)
        active = max(0, total - stale)
        grand = max(1, total + global_bytes)

        # Donut: stale vs active vs global Rust footprint.
        cx, cy, radius = 66, 59, 46
        start = 90
        for value, color in ((stale, STALE), (active, ACCENT),
                             (global_bytes, "#9ca3af")):
            extent = -360 * value / grand
            if abs(extent) > 0.5:
                canvas.create_arc(cx - radius, cy - radius, cx + radius,
                                  cy + radius, start=start, extent=extent,
                                  fill=color, outline=CARD, width=2)
            start += extent
        canvas.create_oval(cx - 30, cy - 30, cx + 30, cy + 30,
                           fill=CARD, outline=CARD)
        canvas.create_text(cx, cy - 7, text=format_bytes(total),
                           font=(UI_FONT, 10, "bold"), fill=INK)
        canvas.create_text(cx, cy + 10, text="in targets",
                           font=(UI_FONT, 7), fill=MUTED)
        legend = ((STALE, f"Stale 30d+  {format_bytes(stale)}"),
                  (ACCENT, f"Active  {format_bytes(active)}"),
                  ("#9ca3af", f".cargo/.rustup  {format_bytes(global_bytes)}"))
        for index, (color, text) in enumerate(legend):
            y = 30 + index * 24
            canvas.create_rectangle(128, y - 6, 140, y + 6, fill=color,
                                    outline=color)
            canvas.create_text(146, y, text=text, anchor=tk.W, fill=INK,
                               font=(UI_FONT, 9))

        # Bars: five largest targets.
        bar_x = max(360, width // 2)
        bar_w = max(120, width - bar_x - 130)
        canvas.create_text(bar_x, 12, text="LARGEST TARGETS", anchor=tk.W,
                           fill=MUTED, font=(UI_FONT, 8, "bold"))
        top = projects[:5]
        peak = max(1, top[0].target_bytes) if top else 1
        for index, project in enumerate(top):
            y = 30 + index * 18
            canvas.create_text(bar_x, y, text=project.name[:22], anchor=tk.W,
                               fill=INK, font=(UI_FONT, 8))
            filled = bar_w * project.target_bytes / peak
            canvas.create_rectangle(bar_x + 130, y - 6,
                                    bar_x + 130 + bar_w, y + 6,
                                    fill="#e5e7eb", outline="#e5e7eb")
            color = STALE if (project.stale_days is not None
                              and project.stale_days >= 30) else ACCENT
            canvas.create_rectangle(bar_x + 130, y - 6,
                                    bar_x + 130 + filled, y + 6,
                                    fill=color, outline=color)
            canvas.create_text(bar_x + 136 + bar_w, y,
                               text=format_bytes(project.target_bytes),
                               anchor=tk.W, fill=MUTED,
                               font=(UI_FONT, 8))

    # ----- roots and scanning -----------------------------------------
    def _status(self, text: str) -> None:
        self.status_label.configure(text=text)

    def _set_detail(self, text: str) -> None:
        self.detail.configure(state=tk.NORMAL)
        self.detail.delete("1.0", tk.END)
        self.detail.insert(tk.END, text)
        self.detail.configure(state=tk.DISABLED)

    def _add_root(self) -> None:
        folder = filedialog.askdirectory(
            title="Choose a folder to scan for Rust projects")
        if folder and folder not in self.root_list.get(0, tk.END):
            self.root_list.insert(tk.END, folder)

    def _remove_root(self) -> None:
        selection = self.root_list.curselection()
        if selection:
            self.root_list.delete(selection[0])

    def _auto_detect(self) -> None:
        self.root_list.delete(0, tk.END)
        for root in all_drives():
            self.root_list.insert(tk.END, str(root))
        self._start_scan()

    def _start_scan(self) -> None:
        roots = [Path(p) for p in self.root_list.get(0, tk.END)]
        if not roots:
            messagebox.showinfo("Acetic", "Add at least one folder first.")
            return
        self.cancelled.clear()
        self.scan_button.configure(state=tk.DISABLED)
        self.cancel_button.configure(state=tk.NORMAL)
        self.progress.pack(fill=tk.X, side=tk.BOTTOM,
                           before=self.status_label)
        self.progress.start(12)
        self.overlay_label.configure(text="Scanning all Rust storage...")
        self.overlay_sub.configure(
            text="Metadata only. Unchanged targets come from the index cache.")
        self._show_loading(True)
        self._status("Scanning...")

        def work() -> None:
            result = scan_roots(
                roots,
                on_progress=lambda found, dirs: self.events.put(
                    ("progress", found, dirs)),
                is_cancelled=self.cancelled.is_set,
            )
            self.events.put(("done", result))

        threading.Thread(target=work, daemon=True).start()

    def _poll_events(self) -> None:
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == "progress":
                    text = (f"Scanning... {event[2]:,} folders, "
                            f"{event[1]} projects found")
                    self._status(text)
                    self.overlay_label.configure(text=text)
                elif event[0] == "done":
                    self._scan_done(event[1])
        except queue.Empty:
            pass
        self.after(100, self._poll_events)

    def _scan_done(self, result: ScanResult) -> None:
        self.result = result
        self.scan_button.configure(state=tk.NORMAL)
        self.cancel_button.configure(state=tk.DISABLED)
        self.progress.stop()
        self.progress.pack_forget()
        self._show_loading(False)
        self._fill_table()
        self._save_settings()
        message = (f"Scan complete in {result.duration_s:.1f}s, "
                   f"{result.scanned_dirs:,} folders, "
                   f"{result.cached_targets} targets from index cache. "
                   "Nothing was deleted.")
        if result.errors:
            message += f" {len(result.errors)} folders were unreadable."
        self._status(message)

    def _fill_table(self) -> None:
        assert self.result is not None
        projects = self.result.projects
        total = sum(p.target_bytes for p in projects)
        stale = [p for p in projects if p.cleanable
                 and p.stale_days is not None and p.stale_days >= 30]
        stale_bytes = sum(p.target_bytes for p in stale)
        global_bytes = (self.result.cargo_home.cargo_bytes
                        + self.result.cargo_home.rustup_bytes)
        self._count_up(self.stat_projects, len(projects), str)
        self._count_up(self.stat_target, total, format_bytes)
        self._count_up(self.stat_stale, stale_bytes, format_bytes)
        self._count_up(self.stat_global, global_bytes, format_bytes)
        self.sub_projects.configure(
            text=f"{sum(p.target_files for p in projects):,} build files")
        self.sub_target.configure(
            text=f"largest {format_bytes(projects[0].target_bytes)}"
            if projects else "no Rust projects found")
        self.sub_stale.configure(text=f"{len(stale)} projects untouched 30d+")
        toolchains = self.result.cargo_home.toolchains
        self.sub_global.configure(
            text=f"{len(toolchains)} toolchains, read only"
            if toolchains else "read only, never auto cleaned")

        self.table.delete(*self.table.get_children())
        self.projects_by_iid.clear()
        self.checked.clear()
        peak = max(1, total)
        for index, project in enumerate(projects):
            iid = str(index)
            self.projects_by_iid[iid] = project
            age = "never built" if project.stale_days is None else \
                "today" if project.stale_days == 0 else f"{project.stale_days}d ago"
            share = project.target_bytes / peak
            bar = "\u2588" * round(share * 6) + f" {share:.0%}"
            tags = []
            if index % 2:
                tags.append("even")
            if project.kind == "orphan-target":
                tags.append("orphan")
            elif project.stale_days is not None and project.stale_days >= 90:
                tags.append("stale")
            self.table.insert("", tk.END, iid=iid, tags=tags, values=(
                UNCHECKED if project.cleanable else "",
                project.name + (f" {project.version}" if project.version else ""),
                project.kind + (f" / {project.member_count}"
                                if project.member_count else ""),
                format_bytes(project.target_bytes) if project.target_path
                else "no target",
                bar,
                age,
                f"{project.target_files:,}",
                str(project.project_path),
            ))
        self._apply_filter()
        self._update_selection()
        self._draw_charts()

    # ----- table interaction ------------------------------------------
    def _on_table_click(self, event: tk.Event) -> None:
        if self.table.identify_column(event.x) != "#1":
            return
        iid = self.table.identify_row(event.y)
        project = self.projects_by_iid.get(iid)
        if project is None or not project.cleanable:
            return
        if iid in self.checked:
            self.checked.discard(iid)
        else:
            self.checked.add(iid)
        values = list(self.table.item(iid, "values"))
        values[0] = CHECKED if iid in self.checked else UNCHECKED
        self.table.item(iid, values=values)
        self._update_selection()

    def _on_table_hover(self, event: tk.Event) -> None:
        iid = self.table.identify_row(event.y)
        if iid == self._hover_iid:
            return
        for target, add in ((self._hover_iid, False), (iid, True)):
            if target and target in self.projects_by_iid:
                tags = [t for t in self.table.item(target, "tags")
                        if t != "hover"]
                if add:
                    tags.append("hover")
                self.table.item(target, tags=tags)
        self._hover_iid = iid or None

    def _sort_by(self, column: str) -> None:
        if column == "check":
            return
        reverse = self._sort_state.get(column, False)
        self._sort_state[column] = not reverse

        def key(iid: str):
            project = self.projects_by_iid[iid]
            return {
                "name": project.name.lower(),
                "kind": project.kind,
                "size": project.target_bytes,
                "share": project.target_bytes,
                "age": project.stale_days if project.stale_days is not None else -1,
                "files": project.target_files,
                "path": str(project.project_path).lower(),
            }[column]

        for position, iid in enumerate(
                sorted(self.table.get_children(), key=key, reverse=reverse)):
            self.table.move(iid, "", position)

    def _apply_filter(self) -> None:
        query = self.search.get().lower()
        for iid, project in self.projects_by_iid.items():
            visible = (not query or query in project.name.lower()
                       or query in str(project.project_path).lower())
            if visible:
                self.table.reattach(iid, "", tk.END)
            else:
                self.table.detach(iid)

    def _stale_threshold(self) -> int:
        return {"All ages": 0, "Stale 7d+": 7,
                "Stale 30d+": 30, "Stale 90d+": 90}[self.stale_var.get()]

    def _select_stale(self) -> None:
        threshold = self._stale_threshold()
        self.checked = {
            iid for iid, project in self.projects_by_iid.items()
            if project.cleanable and project.stale_days is not None
            and project.stale_days >= threshold
        }
        for iid, project in self.projects_by_iid.items():
            if not project.cleanable:
                continue
            values = list(self.table.item(iid, "values"))
            values[0] = CHECKED if iid in self.checked else UNCHECKED
            self.table.item(iid, values=values)
        self._update_selection()

    def _checked_projects(self) -> list[RustProject]:
        return [self.projects_by_iid[iid] for iid in self.checked
                if self.projects_by_iid[iid].cleanable]

    def _update_selection(self) -> None:
        chosen = self._checked_projects()
        self.selection_label.configure(
            text=f"{len(chosen)} selected / "
                 f"{format_bytes(sum(p.target_bytes for p in chosen))}")
        self.clean_button.configure(
            state=tk.NORMAL if chosen else tk.DISABLED)

    def _current_project(self) -> RustProject | None:
        selection = self.table.selection()
        return self.projects_by_iid.get(selection[0]) if selection else None

    def _show_detail(self) -> None:
        project = self._current_project()
        self.open_button.configure(
            state=tk.NORMAL if project else tk.DISABLED)
        if project is None:
            return
        lines = [
            f"{project.name} {project.version or ''}".strip(),
            str(project.project_path), "",
            f"Kind: {project.kind}"
            + (f" ({project.member_count} members)"
               if project.member_count else ""),
            f"Edition: {project.edition or '-'}",
            f"Cargo.lock: {'yes' if project.has_cargo_lock else 'no'}",
            f"Target source: {project.target_source}", "",
            f"Target breakdown ({format_bytes(project.target_bytes)}, "
            f"{project.target_files:,} files):",
        ]
        lines += [f"  {part.name}/  {format_bytes(part.bytes)}"
                  for part in project.breakdown] or \
            ["  No target folder. Nothing to clean."]
        lines += ["", "Safety gate:"]
        lines += [f"  [{'PASS' if c.ok else 'STOP'}] {c.label}\n"
                  f"        {c.detail}" for c in project.safety] or \
            ["  No target, so no deletion is possible."]
        if self.result and self.result.cargo_home.toolchains:
            lines += ["", "Toolchains: "
                      + ", ".join(self.result.cargo_home.toolchains)]
        self._set_detail("\n".join(lines))

    def _open_project(self) -> None:
        project = self._current_project()
        if project is None:
            return
        path = str(project.project_path)
        if sys.platform == "win32":
            os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.run(["open", path], check=False)
        else:
            subprocess.run(["xdg-open", path], check=False)

    # ----- cleaning, export, dialogs ----------------------------------
    def _confirm_clean(self) -> None:
        chosen = self._checked_projects()
        if not chosen:
            return
        mode = self.mode_var.get()
        size = format_bytes(sum(p.target_bytes for p in chosen))
        listing = "\n".join(
            f"{format_bytes(p.target_bytes):>9}  {p.target_path}"
            for p in chosen)
        if mode == "trash":
            text = (f"Move {len(chosen)} target folders ({size}) to the "
                    f"trash?\n\n{listing}\n\nRecoverable until you empty "
                    "the trash. Disk space returns only after that. Source "
                    "code is never touched, and the safety gate runs again "
                    "before removal.")
        else:
            text = (f"Permanently delete {len(chosen)} target folders "
                    f"({size})?\n\n{listing}\n\nThis cannot be undone. Only "
                    "build output is removed. The next cargo build "
                    "recreates it. The safety gate runs again before removal.")
        if not messagebox.askyesno("Confirm clean", text,
                                   default=messagebox.NO):
            return
        self._save_settings()
        results = clean_targets(
            [(p.project_path, p.target_path) for p in chosen
             if p.target_path is not None],
            mode=mode, trash_item=move_to_trash)
        ok = [r for r in results if r.ok]
        failed = [r for r in results if not r.ok]
        message = (f"Cleaned {len(ok)} targets, "
                   f"{format_bytes(sum(r.bytes for r in ok))} "
                   f"{'moved to trash' if mode == 'trash' else 'freed'}.")
        if failed:
            message += f" {len(failed)} refused or failed: {failed[0].error}"
        self._status(message)
        self._start_scan()

    def _export(self) -> None:
        if self.result is None:
            messagebox.showinfo("Acetic", "Run a scan first.")
            return
        path = filedialog.asksaveasfilename(
            title="Export scan report", initialfile="acetic-report.json",
            defaultextension=".json", filetypes=[("JSON", "*.json")])
        if path:
            Path(path).write_text(
                json.dumps(asdict(self.result), indent=2, default=str),
                encoding="utf-8")
            self._status(f"Report saved to {path}")

    def _show_safety(self) -> None:
        messagebox.showinfo(
            "Disk safety",
            "How Acetic scans without hurting your drive:\n\n"
            "1. Metadata only. File contents are never opened. Sizes and "
            "dates come from directory entries, the filesystem index.\n\n"
            "2. Index cache. An unchanged target folder is never re-walked. "
            "Repeat scans touch almost no disk.\n\n"
            "3. System, cloud-placeholder, and reparse-point folders are "
            "skipped, so OneDrive files are never hydrated and network "
            "shares are never woken.\n\n"
            "4. SSD endurance is consumed by writes, not reads. Acetic "
            "writes only a few kilobytes of cache. For HDDs, the cache "
            "avoids repeated seek-heavy walks.\n\n"
            "WizTree reads the NTFS Master File Table directly, which "
            "needs administrator rights and only works on NTFS. Acetic "
            "uses the portable metadata route on Windows, macOS, and "
            "Linux, with no elevation.")

    def _show_about(self) -> None:
        messagebox.showinfo(
            "About Acetic",
            f"Acetic {__version__}\n\n"
            "See what Rust projects and workspaces cost on disk, then "
            "clean target folders safely.\n\n"
            "Python standard library only. Windows, macOS, Linux.\n"
            "Shortcuts: Ctrl+D auto detect, Ctrl+R scan, Esc cancel.")


def main() -> int:
    app = AceticApp()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
