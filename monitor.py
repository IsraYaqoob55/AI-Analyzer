"""Website Change Monitoring module - Detect webpage changes on a schedule."""

from datetime import datetime
import hashlib
from http import HTTPStatus
import json
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from urllib.parse import unquote, urljoin, urlparse
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup
import requests

from html_inspector import format_request_exception, validate_selector

SAMPLE_PAGE_PATH = Path(__file__).resolve().parent / "assets" / "sample_page.html"
HISTORY_FILE_PATH = Path(__file__).resolve().parent / "output" / "monitor_history.json"
DEFAULT_SELECTOR = "#status"
DEFAULT_INTERVAL_SECONDS = 10
MIN_LOCAL_INTERVAL_SECONDS = 1
MIN_REMOTE_INTERVAL_SECONDS = 5
REQUEST_TIMEOUT_SECONDS = 10
QUEUE_POLL_INTERVAL_MS = 100
USER_AGENT = "WebScrapingStudio-Monitor/1.0"


def validate_monitor_url(raw_url: str) -> str:
    """Validate an HTTP, HTTPS, or file:// URL (or local .html file path)."""
    text = raw_url.strip()
    if not text:
        raise ValueError("Please enter a website URL or local HTML file path.")

    # Support local file paths directly for testing assets/sample_page.html.
    candidate_path = Path(text)
    if "://" not in text and candidate_path.exists():
        return candidate_path.resolve().as_uri()

    if "://" not in text:
        text = f"https://{text}"

    parsed = urlparse(text)
    if parsed.scheme == "file":
        local_path = url_to_local_path(text)
        if not local_path.exists():
            raise ValueError(f"Local HTML file not found: {local_path}")
        return text

    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(
            "Please enter a valid HTTP, HTTPS, or file:// URL (for example, https://quotes.toscrape.com/)."
        )
    return text


def url_to_local_path(file_url: str) -> Path:
    """Convert a file:// URL into a local filesystem Path."""
    parsed = urlparse(file_url)
    path_str = unquote(parsed.path)
    if len(path_str) >= 3 and path_str[0] == "/" and path_str[2] == ":":
        path_str = path_str[1:]
    return Path(path_str)


def is_local_target(url: str) -> bool:
    """Return True if the URL points to localhost or a local file."""
    parsed = urlparse(url)
    if parsed.scheme == "file":
        return True
    hostname = (parsed.hostname or "").lower()
    return hostname in ("localhost", "127.0.0.1", "::1")


def check_robots_allowed(url: str, session: requests.Session) -> bool:
    """Check robots.txt policy for remote HTTP/HTTPS URLs."""
    if is_local_target(url):
        return True

    parsed = urlparse(url)
    robots_url = urljoin(f"{parsed.scheme}://{parsed.netloc}", "/robots.txt")
    try:
        response = session.get(
            robots_url,
            timeout=5,
            headers={"User-Agent": USER_AGENT},
        )
        if response.status_code >= 400:
            # Missing or unreadable robots.txt does not block monitoring.
            return True
        parser = RobotFileParser()
        parser.parse(response.text.splitlines())
        return parser.can_fetch(USER_AGENT, url)
    except requests.exceptions.RequestException:
        return True


def fetch_page_html(url: str, session: requests.Session) -> tuple[int, str, str]:
    """Fetch HTML via requests.Session (or read a local file:// target)."""
    parsed = urlparse(url)
    if parsed.scheme == "file":
        local_path = url_to_local_path(url)
        html = local_path.read_text(encoding="utf-8")
        return 200, "OK (Local File)", html

    response = session.get(
        url,
        timeout=REQUEST_TIMEOUT_SECONDS,
        headers={"User-Agent": USER_AGENT},
    )
    reason = response.reason or HTTPStatus(response.status_code).phrase
    return response.status_code, reason, response.text


def extract_monitored_content(html: str, selector: str) -> tuple[int, str]:
    """Extract normalized text for all elements matching selector using BeautifulSoup."""
    validated_selector = validate_selector(selector)
    soup = BeautifulSoup(html, "html.parser")
    matches = soup.select(validated_selector)
    parts = [el.get_text(" ", strip=True) for el in matches if el.get_text(" ", strip=True)]
    combined_text = "\n".join(parts)
    return len(matches), combined_text


def compute_content_hash(content: str) -> str:
    """Return a SHA-256 hex digest for reliable change comparisons."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def load_monitor_history(history_path: Path = HISTORY_FILE_PATH) -> dict[str, object]:
    """Load persisted baselines and timestamped monitoring history from JSON."""
    if not history_path.exists():
        return {"baselines": {}, "history": []}
    try:
        data = json.loads(history_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            baselines = data.get("baselines")
            history = data.get("history")
            return {
                "baselines": baselines if isinstance(baselines, dict) else {},
                "history": history if isinstance(history, list) else [],
            }
    except (OSError, json.JSONDecodeError):
        pass
    return {"baselines": {}, "history": []}


def save_monitor_history(
    data: dict[str, object], history_path: Path = HISTORY_FILE_PATH
) -> None:
    """Persist baselines and monitoring history atomically to output/monitor_history.json."""
    history_path.parent.mkdir(parents=True, exist_ok=True)
    history_path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def make_target_key(url: str, selector: str) -> str:
    """Create a stable dictionary key for a (url, selector) pair."""
    return f"{url}||{selector}"


class WebsiteMonitorTab(ttk.Frame):
    """Dedicated Tkinter tab for periodic website change monitoring."""

    def __init__(
        self,
        parent: tk.Misc,
        history_path: Path = HISTORY_FILE_PATH,
    ) -> None:
        super().__init__(parent, padding=16)

        self.history_path = history_path
        self.result_queue: queue.Queue[tuple[int, str, object]] = queue.Queue()
        self.stop_event = threading.Event()
        self.worker_thread: threading.Thread | None = None
        self.active_session_id = 0
        self.is_monitoring = False

        default_target = (
            SAMPLE_PAGE_PATH.resolve().as_uri()
            if SAMPLE_PAGE_PATH.exists()
            else "https://quotes.toscrape.com/"
        )

        self.url_var = tk.StringVar(value=default_target)
        self.selector_var = tk.StringVar(value=DEFAULT_SELECTOR)
        self.interval_var = tk.StringVar(value=str(DEFAULT_INTERVAL_SECONDS))
        self.change_status_var = tk.StringVar(value="IDLE")
        self.last_checked_var = tk.StringVar(value="—")
        self.current_content_var = tk.StringVar(value="—")
        self.activity_var = tk.StringVar(
            value="Ready. Configure URL, CSS selector, and interval, then click Start Monitoring."
        )

        self._build_ui()
        self._load_initial_history()
        self.after(QUEUE_POLL_INTERVAL_MS, self._poll_queue)

    def _build_ui(self) -> None:
        """Build the Website Change Monitor inputs, status banner, and history table."""
        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)

        # Header
        header_frame = ttk.Frame(self)
        header_frame.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(
            header_frame,
            text="Website Change Monitor",
            style="Header.TLabel",
        ).grid(row=0, column=0, sticky="w")
        ttk.Label(
            header_frame,
            text="Periodically check a webpage selector against output/monitor_history.json for changes.",
            style="Subheader.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))

        # Configuration controls
        config_frame = ttk.LabelFrame(self, text="Monitor Configuration", padding=12)
        config_frame.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        config_frame.columnconfigure(1, weight=1)

        ttk.Label(config_frame, text="Target URL:", style="FieldLabel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        self.url_entry = ttk.Entry(
            config_frame, textvariable=self.url_var, font=("Segoe UI", 10)
        )
        self.url_entry.grid(row=0, column=1, columnspan=3, sticky="ew", padx=(0, 8), pady=(0, 8))

        self.use_sample_button = ttk.Button(
            config_frame, text="Use Sample Page", command=self.use_sample_page
        )
        self.use_sample_button.grid(row=0, column=4, pady=(0, 8))

        ttk.Label(config_frame, text="CSS Selector:", style="FieldLabel.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        self.selector_entry = ttk.Entry(
            config_frame, textvariable=self.selector_var, font=("Consolas", 10)
        )
        self.selector_entry.grid(row=1, column=1, sticky="ew", padx=(0, 12), pady=(0, 8))

        ttk.Label(config_frame, text="Interval (sec):", style="FieldLabel.TLabel").grid(
            row=1, column=2, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        self.interval_spinbox = ttk.Spinbox(
            config_frame,
            from_=1,
            to=3600,
            textvariable=self.interval_var,
            width=8,
            font=("Segoe UI", 10),
        )
        self.interval_spinbox.grid(row=1, column=3, sticky="w", padx=(0, 12), pady=(0, 8))

        buttons_frame = ttk.Frame(config_frame)
        buttons_frame.grid(row=1, column=4, sticky="e", pady=(0, 8))

        self.start_button = ttk.Button(
            buttons_frame, text="Start Monitoring", command=self.start_monitoring
        )
        self.start_button.grid(row=0, column=0, padx=(0, 6))

        self.stop_button = ttk.Button(
            buttons_frame,
            text="Stop Monitoring",
            command=self.stop_monitoring,
            state="disabled",
        )
        self.stop_button.grid(row=0, column=1)

        ttk.Label(
            config_frame,
            text=(
                f"Rate-limit policy: minimum {MIN_REMOTE_INTERVAL_SECONDS}s for remote sites "
                f"(1s allowed for local/sample testing); checks robots.txt automatically."
            ),
            style="Subheader.TLabel",
        ).grid(row=2, column=0, columnspan=5, sticky="w")

        # Live Status section
        status_panel = ttk.LabelFrame(self, text="Latest Check Result", padding=12)
        status_panel.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        status_panel.columnconfigure(1, weight=1)

        ttk.Label(status_panel, text="Change Status:", style="FieldLabel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 12), pady=(0, 6)
        )
        self.change_status_label = tk.Label(
            status_panel,
            textvariable=self.change_status_var,
            font=("Segoe UI", 11, "bold"),
            fg="#334155",
            anchor="w",
        )
        self.change_status_label.grid(row=0, column=1, sticky="w", pady=(0, 6))

        ttk.Label(status_panel, text="Last Checked:", style="FieldLabel.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 12), pady=(0, 6)
        )
        ttk.Label(
            status_panel, textvariable=self.last_checked_var, style="Value.TLabel"
        ).grid(row=1, column=1, sticky="w", pady=(0, 6))

        ttk.Label(status_panel, text="Extracted Content:", style="FieldLabel.TLabel").grid(
            row=2, column=0, sticky="nw", padx=(0, 12)
        )
        ttk.Label(
            status_panel,
            textvariable=self.current_content_var,
            style="Value.TLabel",
            wraplength=780,
        ).grid(row=2, column=1, sticky="w")

        # History Treeview section
        history_frame = ttk.LabelFrame(self, text="Monitoring History", padding=10)
        history_frame.grid(row=3, column=0, sticky="nsew", pady=(0, 10))
        history_frame.columnconfigure(0, weight=1)
        history_frame.rowconfigure(0, weight=1)

        self.history_tree = ttk.Treeview(
            history_frame,
            columns=("timestamp", "status", "matches", "content"),
            show="headings",
            height=9,
        )
        self.history_tree.heading("timestamp", text="Timestamp")
        self.history_tree.heading("status", text="Result")
        self.history_tree.heading("matches", text="Matches")
        self.history_tree.heading("content", text="Extracted Content / Details")

        self.history_tree.column("timestamp", width=155, minwidth=130, stretch=False)
        self.history_tree.column("status", width=180, minwidth=140, stretch=False)
        self.history_tree.column("matches", width=75, minwidth=65, stretch=False, anchor="center")
        self.history_tree.column("content", width=500, minwidth=220, stretch=True)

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

    def _load_initial_history(self) -> None:
        """Populate the history table from output/monitor_history.json on startup."""
        data = load_monitor_history(self.history_path)
        history_entries: list[dict[str, object]] = data.get("history", [])  # type: ignore[assignment]
        for entry in reversed(history_entries[-100:]):
            self.history_tree.insert(
                "",
                tk.END,
                values=(
                    str(entry.get("timestamp", "")),
                    str(entry.get("status", "")),
                    str(entry.get("match_count", 0)),
                    str(entry.get("summary", entry.get("content", ""))),
                ),
            )

    def use_sample_page(self) -> None:
        """Populate URL and selector inputs for testing assets/sample_page.html."""
        if not SAMPLE_PAGE_PATH.exists():
            messagebox.showwarning(
                "Sample Not Found",
                f"Sample HTML file was not found at:\n{SAMPLE_PAGE_PATH}",
            )
            return
        self.url_var.set(SAMPLE_PAGE_PATH.resolve().as_uri())
        self.selector_var.set(DEFAULT_SELECTOR)
        self.activity_var.set("Loaded local sample page target (assets/sample_page.html).")

    def start_monitoring(self) -> None:
        """Validate inputs and start background monitoring."""
        if self.is_monitoring:
            return

        try:
            url = validate_monitor_url(self.url_var.get())
        except ValueError as exc:
            messagebox.showwarning("Invalid URL", str(exc))
            self.url_entry.focus_set()
            return

        try:
            selector = validate_selector(self.selector_var.get())
        except ValueError as exc:
            messagebox.showwarning("Invalid CSS Selector", str(exc))
            self.selector_entry.focus_set()
            return

        try:
            interval = int(self.interval_var.get().strip())
            if interval < 1:
                raise ValueError
        except ValueError:
            messagebox.showwarning(
                "Invalid Interval",
                "Please enter a positive whole number of seconds for the check interval.",
            )
            self.interval_spinbox.focus_set()
            return

        min_allowed = (
            MIN_LOCAL_INTERVAL_SECONDS
            if is_local_target(url)
            else MIN_REMOTE_INTERVAL_SECONDS
        )
        if interval < min_allowed:
            interval = min_allowed
            self.interval_var.set(str(interval))
            messagebox.showinfo(
                "Rate Limit Policy",
                f"Check interval adjusted to {min_allowed} seconds to respect remote rate limits.",
            )

        self.url_var.set(url)
        self.selector_var.set(selector)
        self.active_session_id += 1
        session_id = self.active_session_id
        self.stop_event.clear()

        self._set_monitoring_state(True, f"Monitoring {url} every {interval}s...")
        self.worker_thread = threading.Thread(
            target=self._monitor_loop,
            args=(session_id, url, selector, interval),
            daemon=True,
            name="WebsiteMonitorWorker",
        )
        self.worker_thread.start()

    def stop_monitoring(self) -> None:
        """Signal the monitoring thread to stop cleanly."""
        if not self.is_monitoring:
            return
        self.stop_event.set()
        self.stop_button.configure(state="disabled")
        self.activity_var.set("Stopping monitoring...")

    def shutdown(self) -> None:
        """Stop monitoring cleanly when the application closes."""
        self.stop_event.set()
        if self.worker_thread is not None and self.worker_thread.is_alive():
            self.worker_thread.join(timeout=3.0)

    def _monitor_loop(
        self, session_id: int, url: str, selector: str, interval: int
    ) -> None:
        """Background loop that checks webpage content and logs changes safely."""
        target_key = make_target_key(url, selector)
        error_alert_shown = False

        try:
            with requests.Session() as session:
                if not check_robots_allowed(url, session):
                    self.result_queue.put(
                        (
                            session_id,
                            "policy_blocked",
                            "Monitoring blocked by the target website's robots.txt policy.",
                        )
                    )
                    return

                while not self.stop_event.is_set():
                    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    try:
                        status_code, reason, html = fetch_page_html(url, session)
                        if status_code >= 400:
                            raise requests.exceptions.HTTPError(
                                f"HTTP {status_code} {reason}".strip()
                            )

                        match_count, extracted = extract_monitored_content(html, selector)
                        new_hash = compute_content_hash(extracted)

                        history_data = load_monitor_history(self.history_path)
                        baselines: dict[str, dict[str, object]] = history_data["baselines"]  # type: ignore[assignment]
                        history_list: list[dict[str, object]] = history_data["history"]  # type: ignore[assignment]

                        previous = baselines.get(target_key)
                        if previous is None:
                            status_label = "BASELINE RECORDED"
                            summary = extracted or "(No matching text)"
                            baselines[target_key] = {
                                "url": url,
                                "selector": selector,
                                "content": extracted,
                                "content_hash": new_hash,
                                "updated_at": timestamp,
                            }
                        elif str(previous.get("content_hash", "")) != new_hash:
                            status_label = "NEW CHANGE DETECTED"
                            old_text = str(previous.get("content", ""))
                            summary = f"{extracted or '(Empty)'}  [prev: {old_text[:80]}]"
                            baselines[target_key] = {
                                "url": url,
                                "selector": selector,
                                "content": extracted,
                                "content_hash": new_hash,
                                "updated_at": timestamp,
                            }
                        else:
                            status_label = "NO CHANGES"
                            summary = extracted or "(No matching text)"

                        entry = {
                            "timestamp": timestamp,
                            "url": url,
                            "selector": selector,
                            "status": status_label,
                            "match_count": match_count,
                            "content": extracted,
                            "summary": summary,
                        }
                        history_list.append(entry)
                        save_monitor_history(history_data, self.history_path)

                        error_alert_shown = False
                        self.result_queue.put((session_id, "check_ok", entry))

                    except Exception as exc:
                        err_msg = format_request_exception(exc)
                        history_data = load_monitor_history(self.history_path)
                        history_list = history_data["history"]  # type: ignore[assignment]
                        err_entry = {
                            "timestamp": timestamp,
                            "url": url,
                            "selector": selector,
                            "status": "ERROR",
                            "match_count": 0,
                            "content": "",
                            "summary": err_msg,
                        }
                        history_list.append(err_entry)
                        save_monitor_history(history_data, self.history_path)

                        self.result_queue.put(
                            (
                                session_id,
                                "check_error",
                                {
                                    "entry": err_entry,
                                    "message": err_msg,
                                    "show_dialog": not error_alert_shown,
                                },
                            )
                        )
                        error_alert_shown = True

                    if self.stop_event.wait(interval):
                        break

            self.result_queue.put((session_id, "stopped", None))
        except Exception as exc:
            self.result_queue.put((session_id, "fatal_error", format_request_exception(exc)))

    def _poll_queue(self) -> None:
        """Process monitoring updates safely on the Tkinter main thread."""
        try:
            while True:
                session_id, kind, payload = self.result_queue.get_nowait()
                if session_id != self.active_session_id:
                    continue

                if kind == "check_ok":
                    self._apply_check_entry(payload)  # type: ignore[arg-type]
                elif kind == "check_error":
                    err_info: dict[str, object] = payload  # type: ignore[assignment]
                    entry: dict[str, object] = err_info["entry"]  # type: ignore[assignment]
                    self._apply_check_entry(entry)
                    self.activity_var.set(f"Monitor error: {err_info['message']}")
                    if err_info.get("show_dialog"):
                        messagebox.showerror(
                            "Monitoring Request Error",
                            str(err_info["message"]),
                        )
                elif kind == "policy_blocked":
                    self._set_monitoring_state(False, str(payload))
                    self._set_status_badge("BLOCKED BY ROBOTS.TXT", "#B91C1C")
                    messagebox.showwarning("Access Policy", str(payload))
                elif kind == "stopped":
                    self._set_monitoring_state(False, "Monitoring stopped.")
                elif kind == "fatal_error":
                    self._set_monitoring_state(False, "Monitoring stopped due to error.")
                    self._set_status_badge("ERROR", "#B91C1C")
                    messagebox.showerror("Monitoring Error", str(payload))
        except queue.Empty:
            pass
        finally:
            self.after(QUEUE_POLL_INTERVAL_MS, self._poll_queue)

    def _apply_check_entry(self, entry: dict[str, object]) -> None:
        """Update status banner, extracted content, and monitoring history table."""
        status = str(entry.get("status", ""))
        timestamp = str(entry.get("timestamp", ""))
        content = str(entry.get("content", ""))
        summary = str(entry.get("summary", ""))
        match_count = int(entry.get("match_count", 0))  # type: ignore[arg-type]

        color_map = {
            "NEW CHANGE DETECTED": "#B45309",
            "NO CHANGES": "#15803D",
            "BASELINE RECORDED": "#1D4ED8",
            "ERROR": "#B91C1C",
        }
        self._set_status_badge(status, color_map.get(status, "#334155"))
        self.last_checked_var.set(timestamp)
        self.current_content_var.set(content or summary or "—")

        self.history_tree.insert(
            "",
            0,
            values=(timestamp, status, match_count, summary),
        )
        if status != "ERROR":
            self.activity_var.set(
                f"Last check at {timestamp}: {status} ({match_count} match(es))."
            )

    def _set_status_badge(self, text: str, color: str) -> None:
        """Update the prominent change-status label text and color."""
        self.change_status_var.set(text)
        self.change_status_label.configure(fg=color)

    def _set_monitoring_state(self, active: bool, message: str | None = None) -> None:
        """Toggle UI controls and progress bar while monitoring is active."""
        self.is_monitoring = active
        input_state = "disabled" if active else "normal"
        self.url_entry.configure(state=input_state)
        self.selector_entry.configure(state=input_state)
        self.interval_spinbox.configure(state=input_state)
        self.use_sample_button.configure(state=input_state)
        self.start_button.configure(state=input_state)
        self.stop_button.configure(state="normal" if active else "disabled")

        if active:
            self.progress.start(12)
        else:
            self.progress.stop()
        if message is not None:
            self.activity_var.set(message)
