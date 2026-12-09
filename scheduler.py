"""Task Scheduler module - Run existing scraping tasks on a recurring interval."""

from collections.abc import Callable
from datetime import datetime
import logging
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import requests
import schedule

LOG_DIR = Path(__file__).resolve().parent / "output" / "logs"
DEFAULT_INTERVAL_MINUTES = 1
QUEUE_POLL_INTERVAL_MS = 100
SCHEDULER_TICK_SECONDS = 0.5

TaskRunner = Callable[[], str]


def create_scheduler_logger(log_dir: Path = LOG_DIR) -> tuple[logging.Logger, Path]:
    """Configure a file-backed Python logger inside output/logs/."""
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "scheduler.log"

    logger = logging.getLogger("WebScrapingStudio.Scheduler")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    resolved_target = str(log_file.resolve())
    has_target_handler = any(
        isinstance(handler, logging.FileHandler)
        and getattr(handler, "baseFilename", None) == resolved_target
        for handler in logger.handlers
    )
    if not has_target_handler:
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    return logger, log_file


def _default_fallback_tasks() -> dict[str, TaskRunner]:
    """Provide standalone fallback task runners when scheduler.py runs directly."""

    def fetch_quotes_home() -> str:
        response = requests.get("https://quotes.toscrape.com/", timeout=10)
        response.raise_for_status()
        return f"Fetched quotes.toscrape.com (HTTP {response.status_code}, {len(response.text)} chars)"

    return {"Fetch Quotes Homepage": fetch_quotes_home}


class SchedulerTab(ttk.Frame):
    """Dedicated Tkinter tab for scheduling recurring scraping tasks."""

    def __init__(
        self,
        parent: tk.Misc,
        task_runners: dict[str, TaskRunner] | None = None,
        log_dir: Path = LOG_DIR,
    ) -> None:
        super().__init__(parent, padding=16)

        self.task_runners = task_runners or _default_fallback_tasks()
        self.logger, self.log_file_path = create_scheduler_logger(log_dir)

        self.result_queue: queue.Queue[tuple[int, str, object]] = queue.Queue()
        self.stop_event = threading.Event()
        self.worker_thread: threading.Thread | None = None
        self.active_session_id = 0
        self.is_running = False

        task_names = list(self.task_runners.keys())
        self.selected_task_var = tk.StringVar(value=task_names[0] if task_names else "")
        self.interval_var = tk.StringVar(value=str(DEFAULT_INTERVAL_MINUTES))
        self.status_var = tk.StringVar(value="IDLE")
        self.active_task_var = tk.StringVar(value="—")
        self.last_run_var = tk.StringVar(value="—")
        self.next_run_var = tk.StringVar(value="—")
        self.activity_var = tk.StringVar(
            value="Ready. Select a scraping task and interval (minutes), then click Start Scheduler."
        )

        self._build_ui(task_names)
        self.after(QUEUE_POLL_INTERVAL_MS, self._poll_queue)

    def _build_ui(self, task_names: list[str]) -> None:
        """Build Scheduler configuration, live status, and execution history widgets."""
        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)

        # Header
        header_frame = ttk.Frame(self)
        header_frame.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(
            header_frame,
            text="Task Scheduler",
            style="Header.TLabel",
        ).grid(row=0, column=0, sticky="w")
        ttk.Label(
            header_frame,
            text="Run existing scraping tasks automatically in the background with file logging.",
            style="Subheader.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))

        # Configuration section
        config_frame = ttk.LabelFrame(self, text="Schedule Configuration", padding=12)
        config_frame.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        config_frame.columnconfigure(1, weight=1)

        ttk.Label(config_frame, text="Scraping Task:", style="FieldLabel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        self.task_combo = ttk.Combobox(
            config_frame,
            textvariable=self.selected_task_var,
            values=task_names,
            state="readonly",
            font=("Segoe UI", 10),
        )
        self.task_combo.grid(row=0, column=1, sticky="ew", padx=(0, 12), pady=(0, 8))

        ttk.Label(config_frame, text="Interval (minutes):", style="FieldLabel.TLabel").grid(
            row=0, column=2, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        self.interval_spinbox = ttk.Spinbox(
            config_frame,
            from_=1,
            to=1440,
            textvariable=self.interval_var,
            width=8,
            font=("Segoe UI", 10),
        )
        self.interval_spinbox.grid(row=0, column=3, sticky="w", padx=(0, 12), pady=(0, 8))

        buttons_frame = ttk.Frame(config_frame)
        buttons_frame.grid(row=0, column=4, sticky="e", pady=(0, 8))

        self.start_button = ttk.Button(
            buttons_frame, text="Start Scheduler", command=self.start_scheduler
        )
        self.start_button.grid(row=0, column=0, padx=(0, 6))

        self.stop_button = ttk.Button(
            buttons_frame,
            text="Stop Scheduler",
            command=self.stop_scheduler,
            state="disabled",
        )
        self.stop_button.grid(row=0, column=1)

        ttk.Label(
            config_frame,
            text=f"Execution log file: {self.log_file_path}",
            style="Subheader.TLabel",
        ).grid(row=1, column=0, columnspan=5, sticky="w")

        # Live Status section
        status_panel = ttk.LabelFrame(self, text="Scheduler Status", padding=12)
        status_panel.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        status_panel.columnconfigure(1, weight=1)
        status_panel.columnconfigure(3, weight=1)

        ttk.Label(status_panel, text="Status:", style="FieldLabel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 10), pady=(0, 6)
        )
        self.status_badge = tk.Label(
            status_panel,
            textvariable=self.status_var,
            font=("Segoe UI", 10, "bold"),
            fg="#334155",
            anchor="w",
        )
        self.status_badge.grid(row=0, column=1, sticky="w", pady=(0, 6))

        ttk.Label(status_panel, text="Active Task:", style="FieldLabel.TLabel").grid(
            row=0, column=2, sticky="w", padx=(16, 10), pady=(0, 6)
        )
        ttk.Label(
            status_panel, textvariable=self.active_task_var, style="Value.TLabel"
        ).grid(row=0, column=3, sticky="w", pady=(0, 6))

        ttk.Label(
            status_panel, text="Latest Execution Time:", style="FieldLabel.TLabel"
        ).grid(row=1, column=0, sticky="w", padx=(0, 10))
        ttk.Label(
            status_panel, textvariable=self.last_run_var, style="Value.TLabel"
        ).grid(row=1, column=1, sticky="w")

        ttk.Label(
            status_panel, text="Next Scheduled Run:", style="FieldLabel.TLabel"
        ).grid(row=1, column=2, sticky="w", padx=(16, 10))
        ttk.Label(
            status_panel, textvariable=self.next_run_var, style="Value.TLabel"
        ).grid(row=1, column=3, sticky="w")

        # Execution History Treeview
        history_frame = ttk.LabelFrame(self, text="Execution History", padding=10)
        history_frame.grid(row=3, column=0, sticky="nsew", pady=(0, 10))
        history_frame.columnconfigure(0, weight=1)
        history_frame.rowconfigure(0, weight=1)

        self.history_tree = ttk.Treeview(
            history_frame,
            columns=("timestamp", "task", "status", "details"),
            show="headings",
            height=10,
        )
        self.history_tree.heading("timestamp", text="Timestamp")
        self.history_tree.heading("task", text="Task")
        self.history_tree.heading("status", text="Status")
        self.history_tree.heading("details", text="Details")

        self.history_tree.column("timestamp", width=155, minwidth=130, stretch=False)
        self.history_tree.column("task", width=250, minwidth=160, stretch=False)
        self.history_tree.column("status", width=100, minwidth=80, stretch=False, anchor="center")
        self.history_tree.column("details", width=420, minwidth=200, stretch=True)

        self.history_tree.grid(row=0, column=0, sticky="nsew")

        vscroll = ttk.Scrollbar(
            history_frame, orient="vertical", command=self.history_tree.yview
        )
        vscroll.grid(row=0, column=1, sticky="ns")
        hscroll = ttk.Scrollbar(
            history_frame, orient="horizontal", command=self.history_tree.xview
        )
        hscroll.grid(row=1, column=0, sticky="ew")
        self.history_tree.configure(
            yscrollcommand=vscroll.set,
            xscrollcommand=hscroll.set,
        )

        # Bottom activity bar
        bottom_frame = ttk.Frame(self)
        bottom_frame.grid(row=4, column=0, sticky="ew")
        bottom_frame.columnconfigure(0, weight=1)

        ttk.Label(
            bottom_frame, textvariable=self.activity_var, style="StatusBar.TLabel"
        ).grid(row=0, column=0, sticky="w")

        self.progress = ttk.Progressbar(bottom_frame, mode="indeterminate", length=180)
        self.progress.grid(row=0, column=1, sticky="e", padx=(12, 0))

    def start_scheduler(self) -> None:
        """Validate task and interval, then start the schedule loop in a background thread."""
        if self.is_running:
            return

        task_name = self.selected_task_var.get().strip()
        if task_name not in self.task_runners:
            messagebox.showwarning(
                "Invalid Task",
                "Please select a valid scraping task to schedule.",
            )
            return

        try:
            interval_minutes = int(self.interval_var.get().strip())
            if interval_minutes < 1:
                raise ValueError
        except ValueError:
            messagebox.showwarning(
                "Invalid Interval",
                "Please enter a positive whole number of minutes (1 or greater).",
            )
            self.interval_spinbox.focus_set()
            return

        self.active_session_id += 1
        session_id = self.active_session_id
        self.stop_event.clear()

        self.active_task_var.set(task_name)
        self._set_running_state(
            True,
            status_text=f"RUNNING (Every {interval_minutes} min)",
            status_color="#15803D",
            activity=f"Scheduler started for '{task_name}' every {interval_minutes} minute(s).",
        )
        self.logger.info(
            "Scheduler started: task='%s', interval=%d minute(s)",
            task_name,
            interval_minutes,
        )

        self.worker_thread = threading.Thread(
            target=self._scheduler_loop,
            args=(session_id, task_name, interval_minutes),
            daemon=True,
            name="TaskSchedulerWorker",
        )
        self.worker_thread.start()

    def stop_scheduler(self) -> None:
        """Signal the background scheduler thread to stop safely."""
        if not self.is_running:
            return
        self.stop_event.set()
        self.stop_button.configure(state="disabled")
        self.activity_var.set("Stopping scheduler...")

    def shutdown(self) -> None:
        """Stop the scheduler thread cleanly when the application window closes."""
        self.stop_event.set()
        if self.worker_thread is not None and self.worker_thread.is_alive():
            self.worker_thread.join(timeout=3.0)

    def _scheduler_loop(
        self, session_id: int, task_name: str, interval_minutes: int
    ) -> None:
        """Dedicated background thread running schedule.Scheduler() without blocking GUI."""
        sched = schedule.Scheduler()
        runner = self.task_runners[task_name]

        def execute_job() -> None:
            if self.stop_event.is_set():
                return
            executed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self.logger.info("Running scheduled task '%s'", task_name)
            try:
                details = runner()
                self.logger.info(
                    "Task '%s' completed successfully: %s", task_name, details
                )
                status = "SUCCESS"
                kind = "task_ok"
            except Exception as exc:
                details = f"{type(exc).__name__}: {exc}"
                self.logger.exception("Task '%s' failed with an exception", task_name)
                status = "ERROR"
                kind = "task_error"

            next_run = job.next_run.strftime("%Y-%m-%d %H:%M:%S") if job.next_run else "—"
            self.result_queue.put(
                (
                    session_id,
                    kind,
                    {
                        "timestamp": executed_at,
                        "task": task_name,
                        "status": status,
                        "details": details,
                        "next_run": next_run,
                    },
                )
            )

        job = sched.every(interval_minutes).minutes.do(execute_job)
        initial_next = job.next_run.strftime("%Y-%m-%d %H:%M:%S") if job.next_run else "—"
        self.result_queue.put((session_id, "scheduled", {"next_run": initial_next}))

        while not self.stop_event.is_set():
            sched.run_pending()
            if self.stop_event.wait(SCHEDULER_TICK_SECONDS):
                break

        sched.clear()
        self.logger.info("Scheduler stopped for task '%s'", task_name)
        self.result_queue.put((session_id, "stopped", None))

    def _poll_queue(self) -> None:
        """Consume scheduler events safely on the Tkinter main thread via after()."""
        try:
            while True:
                session_id, kind, payload = self.result_queue.get_nowait()
                if session_id != self.active_session_id:
                    continue

                if kind == "scheduled":
                    info: dict[str, object] = payload  # type: ignore[assignment]
                    self.next_run_var.set(str(info.get("next_run", "—")))
                elif kind in ("task_ok", "task_error"):
                    record: dict[str, object] = payload  # type: ignore[assignment]
                    timestamp = str(record["timestamp"])
                    task_name = str(record["task"])
                    status = str(record["status"])
                    details = str(record["details"])
                    self.last_run_var.set(timestamp)
                    self.next_run_var.set(str(record.get("next_run", "—")))
                    self.history_tree.insert(
                        "",
                        0,
                        values=(timestamp, task_name, status, details),
                    )
                    self.activity_var.set(
                        f"Last execution at {timestamp}: {status} — {details}"
                    )
                elif kind == "stopped":
                    self.next_run_var.set("—")
                    self._set_running_state(
                        False,
                        status_text="STOPPED",
                        status_color="#475569",
                        activity="Scheduler stopped safely.",
                    )
        except queue.Empty:
            pass
        finally:
            self.after(QUEUE_POLL_INTERVAL_MS, self._poll_queue)

    def _set_running_state(
        self,
        running: bool,
        status_text: str,
        status_color: str,
        activity: str,
    ) -> None:
        """Update buttons, progress bar, and status label on the main thread."""
        self.is_running = running
        input_state = "disabled" if running else "normal"
        self.task_combo.configure(state="disabled" if running else "readonly")
        self.interval_spinbox.configure(state=input_state)
        self.start_button.configure(state=input_state)
        self.stop_button.configure(state="normal" if running else "disabled")

        self.status_var.set(status_text)
        self.status_badge.configure(fg=status_color)
        self.activity_var.set(activity)

        if running:
            self.progress.start(12)
        else:
            self.progress.stop()


if __name__ == "__main__":
    root = tk.Tk()
    root.title("Task Scheduler")
    root.geometry("960x640")
    tab = SchedulerTab(root)
    tab.pack(fill="both", expand=True)
    root.mainloop()
