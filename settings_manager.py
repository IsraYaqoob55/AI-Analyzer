"""Application settings and centralized activity logging for the Studio."""

from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime
import json
import logging
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

from ai_analyzer import DEFAULT_GROQ_MODEL, ENV_PATH, GROQ_MODELS, load_groq_api_key

OUTPUT_DIR = Path(__file__).resolve().parent / "output"
LOG_DIR = OUTPUT_DIR / "logs"
SETTINGS_FILE_PATH = OUTPUT_DIR / "app_settings.json"
ACTIVITY_LOG_PATH = LOG_DIR / "app_activity.log"


@dataclass
class AppSettings:
    """Non-secret application configuration persisted to output/app_settings.json."""

    default_url: str = "https://quotes.toscrape.com/"
    request_timeout_seconds: int = 10
    page_delay_seconds: float = 0.4
    groq_model: str = DEFAULT_GROQ_MODEL
    headless_browser: bool = False
    monitor_interval_seconds: int = 10
    scheduler_interval_minutes: int = 1


def load_app_settings(path: Path = SETTINGS_FILE_PATH) -> AppSettings:
    """Load application settings from JSON, falling back to safe defaults."""
    defaults = AppSettings()
    if not path.exists():
        return defaults
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return defaults
        return AppSettings(
            default_url=str(raw.get("default_url", defaults.default_url)),
            request_timeout_seconds=max(
                1, int(raw.get("request_timeout_seconds", defaults.request_timeout_seconds))
            ),
            page_delay_seconds=max(
                0.0, float(raw.get("page_delay_seconds", defaults.page_delay_seconds))
            ),
            groq_model=str(raw.get("groq_model", defaults.groq_model)),
            headless_browser=bool(raw.get("headless_browser", defaults.headless_browser)),
            monitor_interval_seconds=max(
                1, int(raw.get("monitor_interval_seconds", defaults.monitor_interval_seconds))
            ),
            scheduler_interval_minutes=max(
                1, int(raw.get("scheduler_interval_minutes", defaults.scheduler_interval_minutes))
            ),
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return defaults


def save_app_settings(
    settings: AppSettings, path: Path = SETTINGS_FILE_PATH
) -> Path:
    """Persist non-secret application settings to output/app_settings.json."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(asdict(settings), indent=2),
        encoding="utf-8",
    )
    return path


def create_activity_logger(log_dir: Path = LOG_DIR) -> tuple[logging.Logger, Path]:
    """Configure a centralized file logger inside output/logs/app_activity.log."""
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "app_activity.log"

    logger = logging.getLogger("WebScrapingStudio.Activity")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    resolved = str(log_file.resolve())
    has_handler = any(
        isinstance(h, logging.FileHandler) and getattr(h, "baseFilename", None) == resolved
        for h in logger.handlers
    )
    if not has_handler:
        handler = logging.FileHandler(log_file, encoding="utf-8")
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s | %(levelname)s | %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )
        logger.addHandler(handler)
    return logger, log_file


class ActivityLogsView(ttk.Frame):
    """Centralized Activity Logs panel displaying live status messages across modules."""

    def __init__(self, parent: tk.Misc, log_dir: Path = LOG_DIR) -> None:
        super().__init__(parent, padding=20)
        self.logger, self.log_file_path = create_activity_logger(log_dir)
        self.entries: list[tuple[str, str, str]] = []
        self._build_ui()

    def _build_ui(self) -> None:
        """Build the activity logs table and controls."""
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        header = ttk.Frame(self)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        header.columnconfigure(0, weight=1)

        ttk.Label(
            header,
            text="Activity Logs & System Status",
            style="Header.TLabel",
        ).grid(row=0, column=0, sticky="w")
        ttk.Label(
            header,
            text=f"Real-time events across all studio modules (saved to {self.log_file_path}).",
            style="Subheader.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))

        ttk.Button(
            header,
            text="Clear View",
            command=self.clear_view,
        ).grid(row=0, column=1, rowspan=2, sticky="e")

        logs_frame = ttk.LabelFrame(self, text="Recent Events", padding=10)
        logs_frame.grid(row=1, column=0, sticky="nsew")
        logs_frame.columnconfigure(0, weight=1)
        logs_frame.rowconfigure(0, weight=1)

        self.tree = ttk.Treeview(
            logs_frame,
            columns=("timestamp", "source", "message"),
            show="headings",
            height=16,
        )
        self.tree.heading("timestamp", text="Timestamp")
        self.tree.heading("source", text="Module")
        self.tree.heading("message", text="Status / Event")

        self.tree.column("timestamp", width=160, minwidth=130, stretch=False)
        self.tree.column("source", width=165, minwidth=120, stretch=False)
        self.tree.column("message", width=560, minwidth=240, stretch=True)
        self.tree.grid(row=0, column=0, sticky="nsew")

        vscroll = ttk.Scrollbar(logs_frame, orient="vertical", command=self.tree.yview)
        vscroll.grid(row=0, column=1, sticky="ns")
        hscroll = ttk.Scrollbar(logs_frame, orient="horizontal", command=self.tree.xview)
        hscroll.grid(row=1, column=0, sticky="ew")
        self.tree.configure(yscrollcommand=vscroll.set, xscrollcommand=hscroll.set)

    def record_event(self, source: str, message: str) -> None:
        """Append a main-thread status event to the log file and Treeview."""
        clean_msg = message.strip()
        if not clean_msg:
            return
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.entries.insert(0, (timestamp, source, clean_msg))
        if len(self.entries) > 500:
            self.entries = self.entries[:500]
        self.logger.info("[%s] %s", source, clean_msg)
        self.tree.insert("", 0, values=(timestamp, source, clean_msg))

    def clear_view(self) -> None:
        """Clear the displayed activity log table (keeps log file intact)."""
        self.entries.clear()
        for iid in self.tree.get_children():
            self.tree.delete(iid)


class SettingsView(ttk.Frame):
    """Application Settings panel preserving .env and persisting preferences."""

    def __init__(
        self,
        parent: tk.Misc,
        settings: AppSettings,
        on_apply: Callable[[AppSettings], None],
        settings_path: Path = SETTINGS_FILE_PATH,
        env_path: Path = ENV_PATH,
    ) -> None:
        super().__init__(parent, padding=20)
        self.settings = settings
        self.on_apply = on_apply
        self.settings_path = settings_path
        self.env_path = env_path

        self.default_url_var = tk.StringVar(value=settings.default_url)
        self.timeout_var = tk.StringVar(value=str(settings.request_timeout_seconds))
        self.delay_var = tk.StringVar(value=str(settings.page_delay_seconds))
        self.groq_model_var = tk.StringVar(value=settings.groq_model)
        self.headless_var = tk.BooleanVar(value=settings.headless_browser)
        self.monitor_interval_var = tk.StringVar(
            value=str(settings.monitor_interval_seconds)
        )
        self.scheduler_interval_var = tk.StringVar(
            value=str(settings.scheduler_interval_minutes)
        )
        self.env_status_var = tk.StringVar()
        self.status_var = tk.StringVar(
            value=f"Settings are stored in {self.settings_path}."
        )

        self._build_ui()
        self.refresh_env_status()

    def _build_ui(self) -> None:
        """Build the Application Settings form."""
        self.columnconfigure(0, weight=1)

        header = ttk.Frame(self)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        ttk.Label(
            header,
            text="Application Settings",
            style="Header.TLabel",
        ).grid(row=0, column=0, sticky="w")
        ttk.Label(
            header,
            text="Configure scraping defaults, automation preferences, and AI model settings.",
            style="Subheader.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))

        # General & Network section
        form_frame = ttk.LabelFrame(
            self, text="General & Module Defaults", padding=14
        )
        form_frame.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        form_frame.columnconfigure(1, weight=1)

        fields = [
            ("Default Target URL:", self.default_url_var),
            ("HTTP Request Timeout (sec):", self.timeout_var),
            ("Pagination Delay (sec):", self.delay_var),
            ("Monitor Interval (sec):", self.monitor_interval_var),
            ("Scheduler Interval (min):", self.scheduler_interval_var),
        ]
        for row_idx, (label_text, var) in enumerate(fields):
            ttk.Label(form_frame, text=label_text, style="FieldLabel.TLabel").grid(
                row=row_idx, column=0, sticky="w", padx=(0, 14), pady=(0, 10)
            )
            ttk.Entry(form_frame, textvariable=var, font=("Segoe UI", 10)).grid(
                row=row_idx, column=1, sticky="ew", pady=(0, 10)
            )

        ttk.Label(form_frame, text="Default Groq Model:", style="FieldLabel.TLabel").grid(
            row=len(fields), column=0, sticky="w", padx=(0, 14), pady=(0, 10)
        )
        ttk.Combobox(
            form_frame,
            textvariable=self.groq_model_var,
            values=GROQ_MODELS,
            font=("Consolas", 10),
        ).grid(row=len(fields), column=1, sticky="ew", pady=(0, 10))

        ttk.Checkbutton(
            form_frame,
            text="Run Playwright Chromium in Headless Mode by default",
            variable=self.headless_var,
        ).grid(row=len(fields) + 1, column=0, columnspan=2, sticky="w", pady=(4, 0))

        # Environment & Security info (read-only, never reveals secrets or alters .env)
        env_frame = ttk.LabelFrame(
            self, text="Environment & Output Paths", padding=14
        )
        env_frame.grid(row=2, column=0, sticky="ew", pady=(0, 14))
        env_frame.columnconfigure(1, weight=1)

        ttk.Label(env_frame, text=".env / Groq Key Status:", style="FieldLabel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 14), pady=(0, 8)
        )
        ttk.Label(
            env_frame, textvariable=self.env_status_var, style="Value.TLabel"
        ).grid(row=0, column=1, sticky="w", pady=(0, 8))

        ttk.Label(env_frame, text="Output Directory:", style="FieldLabel.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 14)
        )
        ttk.Label(
            env_frame, text=str(OUTPUT_DIR), style="Value.TLabel"
        ).grid(row=1, column=1, sticky="w")

        # Action buttons
        btn_row = ttk.Frame(self)
        btn_row.grid(row=3, column=0, sticky="w", pady=(0, 10))

        ttk.Button(
            btn_row,
            text="Save & Apply Settings",
            command=self.save_and_apply,
        ).grid(row=0, column=0, padx=(0, 8))

        ttk.Button(
            btn_row,
            text="Reset Defaults",
            command=self.reset_defaults,
        ).grid(row=0, column=1)

        ttk.Label(
            self, textvariable=self.status_var, style="StatusBar.TLabel"
        ).grid(row=4, column=0, sticky="w")

    def refresh_env_status(self) -> None:
        """Check whether .env and GROQ_API_KEY are configured without exposing any secret."""
        has_key = bool(load_groq_api_key(self.env_path))
        if has_key:
            self.env_status_var.set(
                "Configured (.env preserved; GROQ_API_KEY detected and hidden)"
            )
        elif self.env_path.exists():
            self.env_status_var.set(
                ".env file present, but GROQ_API_KEY is empty or missing"
            )
        else:
            self.env_status_var.set(
                "No .env file found in project root (add GROQ_API_KEY to enable Groq AI)"
            )

    def save_and_apply(self) -> None:
        """Validate, save to output/app_settings.json, and apply to active modules."""
        default_url = self.default_url_var.get().strip()
        if not default_url:
            messagebox.showwarning("Invalid Setting", "Default Target URL cannot be empty.")
            return

        try:
            timeout = int(self.timeout_var.get().strip())
            if timeout < 1:
                raise ValueError
        except ValueError:
            messagebox.showwarning(
                "Invalid Setting", "HTTP Request Timeout must be a positive integer."
            )
            return

        try:
            delay = float(self.delay_var.get().strip())
            if delay < 0:
                raise ValueError
        except ValueError:
            messagebox.showwarning(
                "Invalid Setting", "Pagination Delay must be 0 or greater."
            )
            return

        try:
            mon_interval = int(self.monitor_interval_var.get().strip())
            sched_interval = int(self.scheduler_interval_var.get().strip())
            if mon_interval < 1 or sched_interval < 1:
                raise ValueError
        except ValueError:
            messagebox.showwarning(
                "Invalid Setting",
                "Monitor and Scheduler intervals must be positive integers.",
            )
            return

        groq_model = self.groq_model_var.get().strip() or DEFAULT_GROQ_MODEL
        updated = AppSettings(
            default_url=default_url,
            request_timeout_seconds=timeout,
            page_delay_seconds=delay,
            groq_model=groq_model,
            headless_browser=bool(self.headless_var.get()),
            monitor_interval_seconds=mon_interval,
            scheduler_interval_minutes=sched_interval,
        )
        save_app_settings(updated, self.settings_path)
        self.settings = updated
        self.on_apply(updated)
        self.status_var.set(f"Settings saved and applied at {datetime.now():%H:%M:%S}.")
        messagebox.showinfo("Settings Saved", "Application settings saved and applied.")

    def reset_defaults(self) -> None:
        """Restore default preference values and apply them."""
        defaults = AppSettings()
        self.default_url_var.set(defaults.default_url)
        self.timeout_var.set(str(defaults.request_timeout_seconds))
        self.delay_var.set(str(defaults.page_delay_seconds))
        self.groq_model_var.set(defaults.groq_model)
        self.headless_var.set(defaults.headless_browser)
        self.monitor_interval_var.set(str(defaults.monitor_interval_seconds))
        self.scheduler_interval_var.set(str(defaults.scheduler_interval_minutes))
        save_app_settings(defaults, self.settings_path)
        self.settings = defaults
        self.on_apply(defaults)
        self.status_var.set("Restored default settings.")
