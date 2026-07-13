#!/usr/bin/env python3
"""
Tkinter GUI for the sync tool.

Run with:
    python sync_gui.py
"""

from __future__ import annotations

from dataclasses import replace
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
from datetime import datetime, timedelta
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from sync_tool import DEFAULT_EXCLUDES, SyncConfig, SyncProgress, human_size, sync_once


APP_TITLE = "Remote Data Sync"
APP_VERSION = "1.1.0"
APP_DIR_NAME = "RemoteDataSync"
LIGHT_COLORS = {
    "app_bg": "#f5f7fb",
    "panel_bg": "#ffffff",
    "text": "#182230",
    "muted": "#667085",
    "border": "#d0d5dd",
    "primary": "#2563eb",
    "primary_hover": "#1d4ed8",
    "secondary": "#ffffff",
    "secondary_hover": "#f2f4f7",
    "secondary_text": "#344054",
    "danger": "#dc2626",
    "danger_hover": "#b91c1c",
    "success": "#16a34a",
    "success_hover": "#15803d",
    "warning": "#f59e0b",
    "warning_hover": "#d97706",
    "disabled_bg": "#e4e7ec",
    "disabled_text": "#98a2b3",
    "badge_idle_bg": "#eef2ff",
    "badge_idle_text": "#3730a3",
    "badge_running_bg": "#dcfce7",
    "badge_running_text": "#166534",
    "badge_error_bg": "#fee2e2",
    "badge_error_text": "#991b1b",
    "input_bg": "#ffffff",
    "log_bg": "#0f172a",
    "log_fg": "#dbeafe",
    "progress_track": "#edf2f7",
}
DARK_COLORS = {
    "app_bg": "#0f172a",
    "panel_bg": "#111827",
    "text": "#f8fafc",
    "muted": "#94a3b8",
    "border": "#334155",
    "primary": "#3b82f6",
    "primary_hover": "#2563eb",
    "secondary": "#1f2937",
    "secondary_hover": "#334155",
    "secondary_text": "#e5e7eb",
    "danger": "#ef4444",
    "danger_hover": "#dc2626",
    "success": "#22c55e",
    "success_hover": "#16a34a",
    "warning": "#f59e0b",
    "warning_hover": "#d97706",
    "disabled_bg": "#1e293b",
    "disabled_text": "#64748b",
    "badge_idle_bg": "#1e293b",
    "badge_idle_text": "#c7d2fe",
    "badge_running_bg": "#052e16",
    "badge_running_text": "#86efac",
    "badge_error_bg": "#450a0a",
    "badge_error_text": "#fecaca",
    "input_bg": "#0b1220",
    "log_bg": "#020617",
    "log_fg": "#bfdbfe",
    "progress_track": "#1e293b",
}
COLORS = LIGHT_COLORS.copy()


def button_palette(variant: str) -> dict[str, str]:
    palettes = {
        "primary": {"bg": COLORS["primary"], "hover": COLORS["primary_hover"], "fg": "#ffffff"},
        "secondary": {"bg": COLORS["secondary"], "hover": COLORS["secondary_hover"], "fg": COLORS["secondary_text"]},
        "danger": {"bg": COLORS["danger"], "hover": COLORS["danger_hover"], "fg": "#ffffff"},
        "success": {"bg": COLORS["success"], "hover": COLORS["success_hover"], "fg": "#ffffff"},
        "warning": {"bg": COLORS["warning"], "hover": COLORS["warning_hover"], "fg": "#ffffff"},
    }
    return palettes[variant]
HELP_TEXT = """Remote Data Sync - Quick Help

Basic workflow
1. Choose Source: the fast local folder on the remote machine.
2. Choose Destination: the network drive folder where other machines can read the data.
3. Set Sync every: how often the app should sync while monitoring.
4. Click Preview if you want to check what would happen without changing files.
5. Click Start monitor to start automatic syncing.

What each button does

Start monitor
Runs one real sync immediately, then keeps syncing again every configured interval until you stop it or close the app. New and changed files are copied to Destination.

Preview
Runs a dry-run. It shows which files would be copied or deleted in the log, but it does not change Source or Destination.

Sync now
Only works while monitoring is active. It runs the next sync immediately instead of waiting for the next scheduled interval.

Stop
Stops the monitor after the current sync operation finishes.

Clear
Clears the on-screen log only. The file log is not deleted.

Browse
Opens a folder picker for Source or Destination.

Profile controls
Save as: save the current settings as a new profile.
Delete: remove the selected profile.
Import: load a profile from a JSON file.
Export: save the selected profile to a JSON file.

Important options

Delete files missing from source
Makes Destination mirror Source. Files that exist only in Destination will be deleted. Use this carefully.

Use checksum compare
Compares file contents instead of only size and modified time. This is more accurate but can be slower on large folders.

Start with Windows
Starts this app automatically when the current Windows user logs in.

Dark mode
Switches the app between light and dark appearance. The choice is saved automatically.

Auto monitor on open
Automatically starts monitoring when the app opens, using the selected profile.

Stable wait
Waits for a changed file to stay stable before copying it. This helps avoid copying Robot Framework output files while they are still being written.

Exclude
One pattern per line. Matching files or folders are skipped.

Log and status
The progress bar shows the current sync progress.
The log shows copied, skipped, deleted, failed, preview, and error messages.
The file log is stored at %APPDATA%\\RemoteDataSync\\logs\\sync.log.
"""


def get_app_data_dir() -> Path:
    base = os.getenv("APPDATA")
    if base:
        return Path(base) / APP_DIR_NAME
    return Path.home() / f".{APP_DIR_NAME}"


APP_DATA_DIR = get_app_data_dir()
SETTINGS_FILE = APP_DATA_DIR / "settings.json"
LOG_DIR = APP_DATA_DIR / "logs"
LOG_FILE = LOG_DIR / "sync.log"
RUN_KEY_NAME = "RemoteDataSync"

if sys.platform == "win32":
    import winreg
else:
    winreg = None


class SyncWorker:
    def __init__(self, config: SyncConfig, event_queue: queue.Queue[tuple[str, object]]) -> None:
        self.config = config
        self.event_queue = event_queue
        self.stop_event = threading.Event()
        self.sync_now_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.consecutive_failures = 0

    def start(self) -> None:
        self.thread = threading.Thread(target=self.run, name="sync-worker", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        self.sync_now_event.set()

    def sync_now(self) -> None:
        self.sync_now_event.set()

    def is_alive(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def log(self, message: str) -> None:
        timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
        self.event_queue.put(("log", f"[{timestamp}] {message}"))

    def progress(self, progress: SyncProgress) -> None:
        self.event_queue.put(("progress", progress))

    def wait_for_next_run(self, wait_seconds: float) -> None:
        deadline = datetime.now() + timedelta(seconds=wait_seconds)
        self.event_queue.put(("next_sync", deadline.strftime("%Y-%m-%d %H:%M:%S")))
        self.sync_now_event.wait(wait_seconds)
        self.sync_now_event.clear()

    def run(self) -> None:
        self.log(f"Source: {self.config.source}")
        self.log(f"Destination: {self.config.destination}")
        self.log(f"Interval: {self.config.interval:.0f}s")
        self.log("Monitor started.")

        while not self.stop_event.is_set():
            started = time.monotonic()
            try:
                stats = sync_once(self.config, logger=self.log, progress_callback=self.progress)
                self.consecutive_failures = 0 if stats.failed == 0 else self.consecutive_failures + 1
                elapsed = time.monotonic() - started
                self.log(
                    "Done: "
                    f"copied={stats.copied}, skipped={stats.skipped}, "
                    f"deleted={stats.deleted}, failed={stats.failed}, "
                    f"bytes={human_size(stats.bytes_copied)}, elapsed={elapsed:.1f}s"
                )
                self.event_queue.put(("last_sync", time.strftime("%Y-%m-%d %H:%M:%S")))
            except Exception as error:
                self.consecutive_failures += 1
                self.log(f"FAILED sync: {error}")
            if self.consecutive_failures == 3:
                self.event_queue.put(("alert", "Sync failed 3 times in a row. Please check the network drive."))

            wait_seconds = max(float(self.config.interval or 1), 1.0)
            self.log(f"Next sync in {wait_seconds:.0f}s.")
            self.wait_for_next_run(wait_seconds)

        self.log("Monitor stopped.")


class SyncApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"{APP_TITLE} {APP_VERSION}")
        self.geometry("1060x720")
        self.minsize(920, 620)

        self.event_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.worker: SyncWorker | None = None
        self.profiles: dict[str, dict] = {}
        self.buttons: list[tk.Button] = []

        self.profile_var = tk.StringVar(value="Default")
        self.source_var = tk.StringVar()
        self.destination_var = tk.StringVar()
        self.interval_var = tk.StringVar(value="60")
        self.stable_seconds_var = tk.StringVar(value="2")
        self.delete_var = tk.BooleanVar(value=False)
        self.checksum_var = tk.BooleanVar(value=False)
        self.startup_var = tk.BooleanVar(value=False)
        self.auto_monitor_var = tk.BooleanVar(value=False)
        self.dark_mode_var = tk.BooleanVar(value=False)
        self.status_var = tk.StringVar(value="Idle")
        self.status_kind = "idle"
        self.current_file_var = tk.StringVar(value="No sync has run yet")
        self.last_sync_var = tk.StringVar(value="Last sync: never")
        self.next_sync_var = tk.StringVar(value="Next sync: not scheduled")

        self.configure_style()
        self.prepare_app_data()
        self.build_ui()
        self.load_settings()
        self.apply_theme()
        self.poll_event_queue()
        self.after(700, self.auto_start_monitor_if_enabled)

        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def prepare_app_data(self) -> None:
        APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 2 * 1024 * 1024:
            backup = LOG_FILE.with_suffix(".log.1")
            if backup.exists():
                backup.unlink()
            LOG_FILE.replace(backup)

    def configure_style(self) -> None:
        self.configure(bg=COLORS["app_bg"])
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(".", font=("Segoe UI", 10))
        style.configure("TFrame", background=COLORS["app_bg"])
        style.configure("Panel.TFrame", background=COLORS["panel_bg"], relief="flat")
        style.configure("Header.TLabel", background=COLORS["app_bg"], foreground=COLORS["text"], font=("Segoe UI", 18, "bold"))
        style.configure("Section.TLabel", background=COLORS["panel_bg"], foreground=COLORS["text"], font=("Segoe UI", 11, "bold"))
        style.configure("Subtle.TLabel", background=COLORS["app_bg"], foreground=COLORS["muted"])
        style.configure("Panel.TLabel", background=COLORS["panel_bg"], foreground=COLORS["secondary_text"])
        style.configure("Theme.TCheckbutton", background=COLORS["app_bg"], foreground=COLORS["muted"])
        style.map("Theme.TCheckbutton", background=[("active", COLORS["app_bg"])], foreground=[("active", COLORS["text"])])
        style.configure("Status.TLabel", background=COLORS["panel_bg"], foreground="#175cd3", font=("Segoe UI", 10, "bold"))
        style.configure("TCheckbutton", background=COLORS["panel_bg"], foreground=COLORS["secondary_text"])
        style.map("TCheckbutton", background=[("active", COLORS["panel_bg"])], foreground=[("active", COLORS["text"])])
        style.configure("TEntry", fieldbackground=COLORS["input_bg"], foreground=COLORS["text"], bordercolor=COLORS["border"], lightcolor=COLORS["border"], darkcolor=COLORS["border"])
        style.configure("TCombobox", fieldbackground=COLORS["input_bg"], foreground=COLORS["text"], bordercolor=COLORS["border"], lightcolor=COLORS["border"], darkcolor=COLORS["border"])
        style.configure("Horizontal.TProgressbar", troughcolor=COLORS["progress_track"], background=COLORS["primary"], bordercolor=COLORS["progress_track"], lightcolor=COLORS["primary"], darkcolor=COLORS["primary"])

    def make_button(
        self,
        parent,
        text: str,
        command,
        variant: str = "secondary",
        state: str = "normal",
        width: int | None = None,
    ) -> tk.Button:
        colors = button_palette(variant)
        button = tk.Button(
            parent,
            text=text,
            command=command,
            bg=colors["bg"],
            fg=colors["fg"],
            activebackground=colors["hover"],
            activeforeground=colors["fg"],
            disabledforeground=COLORS["disabled_text"],
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=COLORS["border"] if variant == "secondary" else colors["bg"],
            highlightcolor=COLORS["border"] if variant == "secondary" else colors["bg"],
            padx=14,
            pady=7,
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
            width=width or 0,
        )
        button._normal_bg = colors["bg"]
        button._hover_bg = colors["hover"]
        button._normal_fg = colors["fg"]
        button._variant = variant
        button.bind("<Enter>", lambda _event, item=button: self.on_button_hover(item, True))
        button.bind("<Leave>", lambda _event, item=button: self.on_button_hover(item, False))
        self.set_button_state(button, state)
        self.buttons.append(button)
        return button

    def on_button_hover(self, button: tk.Button, hovering: bool) -> None:
        if str(button["state"]) != "normal":
            return
        button.configure(bg=button._hover_bg if hovering else button._normal_bg)

    def set_button_state(self, button: tk.Button, state: str) -> None:
        button.configure(state=state)
        if state == "disabled":
            button.configure(bg=COLORS["disabled_bg"], fg=COLORS["disabled_text"], cursor="arrow")
            return
        button.configure(bg=button._normal_bg, fg=button._normal_fg, cursor="hand2")

    def refresh_button_theme(self, button: tk.Button) -> None:
        colors = button_palette(button._variant)
        button._normal_bg = colors["bg"]
        button._hover_bg = colors["hover"]
        button._normal_fg = colors["fg"]
        button.configure(
            activebackground=colors["hover"],
            activeforeground=colors["fg"],
            disabledforeground=COLORS["disabled_text"],
            highlightbackground=COLORS["border"] if button._variant == "secondary" else colors["bg"],
            highlightcolor=COLORS["border"] if button._variant == "secondary" else colors["bg"],
        )
        self.set_button_state(button, str(button["state"]))

    def toggle_dark_mode(self) -> None:
        self.apply_theme()
        self.save_settings()

    def apply_theme(self) -> None:
        COLORS.clear()
        COLORS.update(DARK_COLORS if self.dark_mode_var.get() else LIGHT_COLORS)
        self.configure_style()
        self.apply_theme_to_widget(self)
        for button in self.buttons:
            self.refresh_button_theme(button)
        if hasattr(self, "exclude_text"):
            self.exclude_text.configure(
                bg=COLORS["input_bg"],
                fg=COLORS["text"],
                insertbackground=COLORS["text"],
                highlightbackground=COLORS["border"],
                highlightcolor=COLORS["primary"],
            )
        if hasattr(self, "log_text"):
            self.log_text.configure(
                bg=COLORS["log_bg"],
                fg=COLORS["log_fg"],
                insertbackground=COLORS["log_fg"],
            )
        self.set_status(self.status_var.get(), self.status_kind)

    def apply_theme_to_widget(self, widget: tk.Widget) -> None:
        if isinstance(widget, tk.Toplevel):
            widget.configure(bg=COLORS["app_bg"])
        elif isinstance(widget, tk.Label):
            current_bg = str(widget.cget("bg"))
            badge_backgrounds = {
                LIGHT_COLORS["badge_idle_bg"],
                LIGHT_COLORS["badge_running_bg"],
                LIGHT_COLORS["badge_error_bg"],
                DARK_COLORS["badge_idle_bg"],
                DARK_COLORS["badge_running_bg"],
                DARK_COLORS["badge_error_bg"],
            }
            if current_bg not in badge_backgrounds:
                widget.configure(bg=COLORS["app_bg"], fg=COLORS["text"])

        for child in widget.winfo_children():
            self.apply_theme_to_widget(child)

    def build_ui(self) -> None:
        outer = ttk.Frame(self, padding=20)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(3, weight=1)

        header = ttk.Frame(outer)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 16))
        header.columnconfigure(0, weight=1)

        ttk.Label(header, text=APP_TITLE, style="Header.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(
            header,
            text="Sync local test output to a network drive until you close the app.",
            style="Subtle.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(4, 0))
        ttk.Checkbutton(
            header,
            text="Dark mode",
            variable=self.dark_mode_var,
            command=self.toggle_dark_mode,
            style="Theme.TCheckbutton",
        ).grid(row=0, column=1, rowspan=2, sticky="e", padx=(0, 14))
        self.make_button(header, "Help", self.show_help, "secondary").grid(row=0, column=2, rowspan=2, sticky="e")

        settings = ttk.Frame(outer, style="Panel.TFrame", padding=16)
        settings.grid(row=1, column=0, sticky="ew", pady=(0, 14))
        settings.columnconfigure(1, weight=1)

        ttk.Label(settings, text="Settings", style="Section.TLabel").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 12))
        ttk.Label(settings, text="Profile", style="Panel.TLabel").grid(row=1, column=0, sticky="w", pady=(0, 10))
        profile_frame = ttk.Frame(settings, style="Panel.TFrame")
        profile_frame.grid(row=1, column=1, sticky="ew", pady=(0, 10))
        profile_frame.columnconfigure(0, weight=1)
        self.profile_combo = ttk.Combobox(profile_frame, textvariable=self.profile_var, state="readonly")
        self.profile_combo.grid(row=0, column=0, sticky="ew")
        self.profile_combo.bind("<<ComboboxSelected>>", self.on_profile_selected)
        self.make_button(profile_frame, "Save as", self.save_profile_as, "secondary").grid(row=0, column=1, padx=(8, 0))
        self.make_button(profile_frame, "Delete", self.delete_profile, "danger").grid(row=0, column=2, padx=(8, 0))
        self.make_button(profile_frame, "Import", self.import_profile, "secondary").grid(row=0, column=3, padx=(8, 0))
        self.make_button(profile_frame, "Export", self.export_profile, "secondary").grid(row=0, column=4, padx=(8, 0))

        self.add_path_row(settings, 2, "Source", self.source_var, self.choose_source)
        self.add_path_row(settings, 3, "Destination", self.destination_var, self.choose_destination)

        ttk.Label(settings, text="Sync every", style="Panel.TLabel").grid(row=4, column=0, sticky="w", pady=(10, 0))
        interval_frame = ttk.Frame(settings, style="Panel.TFrame")
        interval_frame.grid(row=4, column=1, sticky="w", pady=(10, 0))
        interval_spin = ttk.Spinbox(interval_frame, from_=5, to=86400, increment=5, textvariable=self.interval_var, width=10)
        interval_spin.pack(side="left")
        ttk.Label(interval_frame, text="seconds", style="Panel.TLabel").pack(side="left", padx=(8, 0))

        ttk.Label(settings, text="Stable wait", style="Panel.TLabel").grid(row=5, column=0, sticky="w", pady=(10, 0))
        stable_frame = ttk.Frame(settings, style="Panel.TFrame")
        stable_frame.grid(row=5, column=1, sticky="w", pady=(10, 0))
        stable_spin = ttk.Spinbox(
            stable_frame,
            from_=0,
            to=60,
            increment=1,
            textvariable=self.stable_seconds_var,
            width=10,
        )
        stable_spin.pack(side="left")
        ttk.Label(stable_frame, text="seconds before copying changed files", style="Panel.TLabel").pack(
            side="left", padx=(8, 0)
        )

        options = ttk.Frame(settings, style="Panel.TFrame")
        options.grid(row=6, column=1, sticky="w", pady=(12, 0))
        ttk.Checkbutton(options, text="Delete files missing from source", variable=self.delete_var).pack(side="left")
        ttk.Checkbutton(options, text="Use checksum compare", variable=self.checksum_var).pack(side="left", padx=(18, 0))
        ttk.Checkbutton(options, text="Start with Windows", variable=self.startup_var).pack(side="left", padx=(18, 0))
        ttk.Checkbutton(options, text="Auto monitor on open", variable=self.auto_monitor_var).pack(side="left", padx=(18, 0))

        ttk.Label(settings, text="Exclude", style="Panel.TLabel").grid(row=7, column=0, sticky="nw", pady=(12, 0))
        self.exclude_text = tk.Text(
            settings,
            height=4,
            wrap="none",
            relief="flat",
            borderwidth=0,
            highlightthickness=1,
            highlightbackground=COLORS["border"],
            highlightcolor=COLORS["primary"],
            bg=COLORS["input_bg"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            font=("Consolas", 10),
            padx=8,
            pady=8,
        )
        self.exclude_text.grid(row=7, column=1, sticky="ew", pady=(12, 0))
        self.exclude_text.insert("1.0", "*.tmp\n*.lock\nlogs/debug/**")

        progress_panel = ttk.Frame(outer, style="Panel.TFrame", padding=12)
        progress_panel.grid(row=2, column=0, sticky="ew", pady=(0, 14))
        progress_panel.columnconfigure(0, weight=1)

        ttk.Label(progress_panel, text="Progress", style="Section.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 10))
        self.progress_bar = ttk.Progressbar(progress_panel, mode="determinate", maximum=100)
        self.progress_bar.grid(row=1, column=0, sticky="ew")
        ttk.Label(progress_panel, textvariable=self.current_file_var, style="Panel.TLabel").grid(
            row=2, column=0, sticky="w", pady=(8, 0)
        )
        timing = ttk.Frame(progress_panel, style="Panel.TFrame")
        timing.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        timing.columnconfigure(1, weight=1)
        ttk.Label(timing, textvariable=self.last_sync_var, style="Panel.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(timing, textvariable=self.next_sync_var, style="Panel.TLabel").grid(row=0, column=1, sticky="e")

        controls = ttk.Frame(outer)
        controls.grid(row=4, column=0, sticky="ew", pady=(12, 0))
        controls.columnconfigure(4, weight=1)

        self.start_button = self.make_button(controls, "Start monitor", self.start_monitor, "primary")
        self.start_button.grid(row=0, column=0, sticky="w")
        self.preview_button = self.make_button(controls, "Preview", self.preview_sync, "secondary")
        self.preview_button.grid(row=0, column=1, sticky="w", padx=(10, 0))
        self.sync_now_button = self.make_button(controls, "Sync now", self.sync_now, "success", state="disabled")
        self.sync_now_button.grid(row=0, column=2, sticky="w", padx=(10, 0))
        self.stop_button = self.make_button(controls, "Stop", self.stop_monitor, "danger", state="disabled")
        self.stop_button.grid(row=0, column=3, sticky="w", padx=(10, 0))
        self.status_badge = tk.Label(
            controls,
            textvariable=self.status_var,
            bg=COLORS["badge_idle_bg"],
            fg=COLORS["badge_idle_text"],
            padx=12,
            pady=6,
            font=("Segoe UI", 10, "bold"),
        )
        self.status_badge.grid(row=0, column=5, sticky="e")

        log_panel = ttk.Frame(outer, style="Panel.TFrame", padding=12)
        log_panel.grid(row=3, column=0, sticky="nsew")
        log_panel.columnconfigure(0, weight=1)
        log_panel.rowconfigure(1, weight=1)

        log_header = ttk.Frame(log_panel, style="Panel.TFrame")
        log_header.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        log_header.columnconfigure(0, weight=1)
        ttk.Label(log_header, text="Activity log", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        self.make_button(log_header, "Clear", self.clear_log, "secondary").grid(row=0, column=1, sticky="e")

        log_frame = ttk.Frame(log_panel, style="Panel.TFrame")
        log_frame.grid(row=1, column=0, sticky="nsew")
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)

        self.log_text = tk.Text(
            log_frame,
            wrap="word",
            state="disabled",
            bg=COLORS["log_bg"],
            fg=COLORS["log_fg"],
            insertbackground=COLORS["log_fg"],
            relief="flat",
            font=("Consolas", 10),
        )
        self.log_text.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_text.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=scrollbar.set)

    def add_path_row(self, parent: ttk.Frame, row: int, label: str, variable: tk.StringVar, command) -> None:
        ttk.Label(parent, text=label, style="Panel.TLabel").grid(row=row, column=0, sticky="w", pady=(0, 10))
        entry = ttk.Entry(parent, textvariable=variable)
        entry.grid(row=row, column=1, sticky="ew", padx=(0, 10), pady=(0, 10))
        self.make_button(parent, "Browse", command, "secondary").grid(row=row, column=2, sticky="e", pady=(0, 10))

    def show_help(self) -> None:
        window = tk.Toplevel(self)
        window.title("Help - Remote Data Sync")
        window.geometry("720x640")
        window.minsize(560, 420)
        window.configure(bg=COLORS["app_bg"])
        window.transient(self)

        container = ttk.Frame(window, padding=16)
        container.pack(fill="both", expand=True)
        container.columnconfigure(0, weight=1)
        container.rowconfigure(1, weight=1)

        ttk.Label(container, text="Help", style="Header.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 12))

        text_frame = ttk.Frame(container, style="Panel.TFrame")
        text_frame.grid(row=1, column=0, sticky="nsew")
        text_frame.columnconfigure(0, weight=1)
        text_frame.rowconfigure(0, weight=1)

        help_text = tk.Text(
            text_frame,
            wrap="word",
            bg=COLORS["panel_bg"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            relief="flat",
            font=("Segoe UI", 10),
            padx=12,
            pady=12,
        )
        help_text.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(text_frame, orient="vertical", command=help_text.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        help_text.configure(yscrollcommand=scrollbar.set)
        help_text.insert("1.0", HELP_TEXT)
        help_text.configure(state="disabled")

        self.make_button(container, "Close", window.destroy, "primary").grid(row=2, column=0, sticky="e", pady=(12, 0))

    def choose_source(self) -> None:
        path = filedialog.askdirectory(title="Choose source folder")
        if path:
            self.source_var.set(path)

    def choose_destination(self) -> None:
        path = filedialog.askdirectory(title="Choose destination folder")
        if path:
            self.destination_var.set(path)

    def get_form_settings(self) -> dict:
        excludes = [
            line.strip()
            for line in self.exclude_text.get("1.0", "end").splitlines()
            if line.strip()
        ]
        return {
            "source": self.source_var.get().strip(),
            "destination": self.destination_var.get().strip(),
            "interval": self.interval_var.get().strip(),
            "stable_seconds": self.stable_seconds_var.get().strip(),
            "delete": self.delete_var.get(),
            "checksum": self.checksum_var.get(),
            "auto_monitor": self.auto_monitor_var.get(),
            "exclude": excludes,
        }

    def apply_form_settings(self, data: dict) -> None:
        self.source_var.set(data.get("source", ""))
        self.destination_var.set(data.get("destination", ""))
        self.interval_var.set(str(data.get("interval", "60")))
        self.stable_seconds_var.set(str(data.get("stable_seconds", "2")))
        self.delete_var.set(bool(data.get("delete", False)))
        self.checksum_var.set(bool(data.get("checksum", False)))
        self.auto_monitor_var.set(bool(data.get("auto_monitor", False)))

        excludes = data.get("exclude", ["*.tmp", "*.lock", "logs/debug/**"])
        self.exclude_text.delete("1.0", "end")
        if isinstance(excludes, list):
            self.exclude_text.insert("1.0", "\n".join(str(item) for item in excludes))

    def refresh_profile_combo(self) -> None:
        if not self.profiles:
            self.profiles["Default"] = self.get_form_settings()
        names = sorted(self.profiles)
        self.profile_combo.configure(values=names)
        if self.profile_var.get() not in self.profiles:
            self.profile_var.set(names[0])

    def on_profile_selected(self, _event=None) -> None:
        profile = self.profiles.get(self.profile_var.get())
        if profile:
            self.apply_form_settings(profile)

    def save_current_profile(self) -> None:
        self.profiles[self.profile_var.get() or "Default"] = self.get_form_settings()

    def save_profile_as(self) -> None:
        name = simpledialog.askstring(APP_TITLE, "Profile name:", parent=self)
        if not name:
            return
        name = name.strip()
        if not name:
            return
        self.profile_var.set(name)
        self.save_current_profile()
        self.refresh_profile_combo()
        self.save_settings()

    def delete_profile(self) -> None:
        name = self.profile_var.get()
        if len(self.profiles) <= 1:
            messagebox.showinfo(APP_TITLE, "At least one profile is required.")
            return
        if not messagebox.askyesno(APP_TITLE, f"Delete profile '{name}'?"):
            return
        self.profiles.pop(name, None)
        self.profile_var.set(sorted(self.profiles)[0])
        self.refresh_profile_combo()
        self.on_profile_selected()
        self.save_settings()

    def import_profile(self) -> None:
        path = filedialog.askopenfilename(
            title="Import profile",
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            messagebox.showerror(APP_TITLE, f"Could not import profile: {error}")
            return

        profile_data = data.get("profile", data)
        name = str(data.get("name") or Path(path).stem or "Imported").strip()
        self.profiles[name] = profile_data
        self.profile_var.set(name)
        self.refresh_profile_combo()
        self.apply_form_settings(profile_data)
        self.save_settings()

    def export_profile(self) -> None:
        self.save_current_profile()
        name = self.profile_var.get()
        path = filedialog.asksaveasfilename(
            title="Export profile",
            defaultextension=".json",
            initialfile=f"{name}.json",
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
        )
        if not path:
            return
        data = {"name": name, "profile": self.profiles[name]}
        try:
            Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")
        except OSError as error:
            messagebox.showerror(APP_TITLE, f"Could not export profile: {error}")

    def append_log(self, message: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", message + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")
        self.write_file_log(message)

    def write_file_log(self, message: str) -> None:
        try:
            with LOG_FILE.open("a", encoding="utf-8") as file:
                file.write(message + "\n")
        except OSError:
            pass

    def clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def poll_event_queue(self) -> None:
        while True:
            try:
                event_type, payload = self.event_queue.get_nowait()
            except queue.Empty:
                break
            if event_type == "log":
                self.append_log(str(payload))
            elif event_type == "progress" and isinstance(payload, SyncProgress):
                self.update_progress(payload)
            elif event_type == "last_sync":
                self.last_sync_var.set(f"Last sync: {payload}")
            elif event_type == "next_sync":
                self.next_sync_var.set(f"Next sync: {payload}")
            elif event_type == "preview_done":
                self.set_button_state(self.preview_button, "normal")
                self.set_status("Idle", "idle")
            elif event_type == "alert":
                self.set_status("Sync errors detected", "error")
                messagebox.showwarning(APP_TITLE, str(payload))

        if self.worker and not self.worker.is_alive() and self.stop_button["state"] == "normal":
            self.set_running(False)

        self.after(150, self.poll_event_queue)

    def update_progress(self, progress: SyncProgress) -> None:
        if progress.phase == "scanning":
            self.progress_bar.configure(value=0)
            self.current_file_var.set("Scanning source files...")
            return
        if progress.phase == "deleting":
            self.current_file_var.set("Deleting stale destination entries...")
            return
        if progress.phase == "done":
            self.progress_bar.configure(value=100)
            self.current_file_var.set(f"Sync complete. Copied {human_size(progress.bytes_copied)}.")
            return

        if progress.total > 0:
            self.progress_bar.configure(value=(progress.current / progress.total) * 100)
            self.current_file_var.set(f"{progress.current}/{progress.total}: {progress.relative_path}")
        else:
            self.progress_bar.configure(value=0)
            self.current_file_var.set(progress.relative_path or "Syncing...")

    def build_config(self) -> SyncConfig:
        source_text = self.source_var.get().strip()
        destination_text = self.destination_var.get().strip()
        if not source_text:
            raise ValueError("Source folder is required.")
        if not destination_text:
            raise ValueError("Destination folder is required.")

        source = Path(source_text)
        destination = Path(destination_text)
        if not source.exists() or not source.is_dir():
            raise ValueError(f"Source folder does not exist: {source}")

        try:
            interval = float(self.interval_var.get())
        except ValueError as error:
            raise ValueError("Sync interval must be a number.") from error
        if interval < 5:
            raise ValueError("Sync interval must be at least 5 seconds.")
        try:
            stable_seconds = float(self.stable_seconds_var.get())
        except ValueError as error:
            raise ValueError("Stable wait must be a number.") from error
        if stable_seconds < 0:
            raise ValueError("Stable wait must be zero or greater.")

        excludes = tuple(
            line.strip()
            for line in self.exclude_text.get("1.0", "end").splitlines()
            if line.strip()
        )

        return SyncConfig(
            source=source,
            destination=destination,
            delete=self.delete_var.get(),
            dry_run=False,
            checksum=self.checksum_var.get(),
            excludes=tuple(DEFAULT_EXCLUDES) + excludes,
            retries=3,
            retry_delay=2.0,
            interval=interval,
            stable_seconds=stable_seconds,
        )

    def start_monitor(self) -> None:
        if self.worker and self.worker.is_alive():
            return

        try:
            config = self.build_config()
        except ValueError as error:
            messagebox.showerror(APP_TITLE, str(error))
            return

        if config.delete:
            confirmed = messagebox.askyesno(
                APP_TITLE,
                "Delete mode is enabled.\n\nFiles in destination that do not exist in source will be deleted. Continue?",
            )
            if not confirmed:
                return

        self.save_settings()
        self.apply_startup_setting()
        self.worker = SyncWorker(config, self.event_queue)
        self.worker.start()
        self.set_running(True)

    def auto_start_monitor_if_enabled(self) -> None:
        if not self.auto_monitor_var.get():
            return
        try:
            self.build_config()
        except ValueError as error:
            self.event_queue.put(("log", f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Auto monitor skipped: {error}"))
            return
        self.start_monitor()

    def sync_now(self) -> None:
        if self.worker and self.worker.is_alive():
            self.worker.sync_now()
            self.event_queue.put(("log", f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Sync requested now."))

    def preview_sync(self) -> None:
        if self.worker and self.worker.is_alive():
            messagebox.showinfo(APP_TITLE, "Stop monitor before running preview.")
            return
        try:
            config = replace(self.build_config(), dry_run=True)
        except ValueError as error:
            messagebox.showerror(APP_TITLE, str(error))
            return

        self.set_button_state(self.preview_button, "disabled")
        self.set_status("Previewing", "idle")

        def run_preview() -> None:
            try:
                self.event_queue.put(("log", f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Preview started."))
                stats = sync_once(config, logger=lambda message: self.event_queue.put(("log", message)))
                self.event_queue.put(
                    (
                        "log",
                        f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Preview done: "
                        f"copy={stats.copied}, delete={stats.deleted}, skip={stats.skipped}",
                    )
                )
            except Exception as error:
                self.event_queue.put(("log", f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Preview failed: {error}"))
            finally:
                self.event_queue.put(("preview_done", ""))

        threading.Thread(target=run_preview, name="preview-sync", daemon=True).start()

    def stop_monitor(self) -> None:
        if self.worker:
            self.worker.stop()
            self.event_queue.put(("log", f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Stopping monitor..."))
        self.set_running(False)

    def set_running(self, running: bool) -> None:
        state = "disabled" if running else "normal"
        self.set_button_state(self.start_button, state)
        self.set_button_state(self.preview_button, state)
        self.set_button_state(self.sync_now_button, "normal" if running else "disabled")
        self.set_button_state(self.stop_button, "normal" if running else "disabled")
        self.set_status("Monitoring" if running else "Idle", "running" if running else "idle")
        if not running:
            self.next_sync_var.set("Next sync: not scheduled")

    def set_status(self, text: str, kind: str) -> None:
        self.status_var.set(text)
        self.status_kind = kind
        if not hasattr(self, "status_badge"):
            return
        if kind == "running":
            self.status_badge.configure(bg=COLORS["badge_running_bg"], fg=COLORS["badge_running_text"])
        elif kind == "error":
            self.status_badge.configure(bg=COLORS["badge_error_bg"], fg=COLORS["badge_error_text"])
        else:
            self.status_badge.configure(bg=COLORS["badge_idle_bg"], fg=COLORS["badge_idle_text"])

    def load_settings(self) -> None:
        self.startup_var.set(self.is_startup_enabled())
        if not SETTINGS_FILE.exists():
            self.profiles["Default"] = self.get_form_settings()
            self.refresh_profile_combo()
            return
        try:
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.profiles["Default"] = self.get_form_settings()
            self.refresh_profile_combo()
            return

        self.dark_mode_var.set(bool(data.get("dark_mode", False)))
        if isinstance(data.get("profiles"), dict):
            self.profiles = data["profiles"]
            self.profile_var.set(str(data.get("current_profile", "Default")))
        else:
            self.profiles = {"Default": data}
            self.profile_var.set("Default")

        self.refresh_profile_combo()
        self.on_profile_selected()

    def save_settings(self) -> None:
        self.save_current_profile()
        data = {
            "current_profile": self.profile_var.get(),
            "profiles": self.profiles,
            "start_with_windows": self.startup_var.get(),
            "dark_mode": self.dark_mode_var.get(),
        }
        SETTINGS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
        self.apply_startup_setting()

    def is_startup_enabled(self) -> bool:
        if winreg is None:
            return False
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
                winreg.QueryValueEx(key, RUN_KEY_NAME)
            return True
        except OSError:
            return False

    def startup_command(self) -> str:
        if getattr(sys, "frozen", False):
            return f'"{sys.executable}"'
        return f'"{sys.executable}" "{Path(__file__).resolve()}"'

    def apply_startup_setting(self) -> None:
        if winreg is None:
            return
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run",
                0,
                winreg.KEY_SET_VALUE,
            ) as key:
                if self.startup_var.get():
                    winreg.SetValueEx(key, RUN_KEY_NAME, 0, winreg.REG_SZ, self.startup_command())
                else:
                    try:
                        winreg.DeleteValue(key, RUN_KEY_NAME)
                    except FileNotFoundError:
                        pass
        except OSError as error:
            self.event_queue.put(("log", f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Startup setting failed: {error}"))

    def on_close(self) -> None:
        self.save_settings()
        if self.worker and self.worker.is_alive():
            self.worker.stop()
        self.destroy()


def main() -> None:
    app = SyncApp()
    app.mainloop()


if __name__ == "__main__":
    main()
