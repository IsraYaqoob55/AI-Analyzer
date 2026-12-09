"""Browser Automation module - Control Playwright Chromium safely from Tkinter."""

from datetime import datetime
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from playwright.sync_api import (
    Browser,
    BrowserContext,
    Error as PlaywrightError,
    Page,
    Playwright,
    TimeoutError as PlaywrightTimeoutError,
    sync_playwright,
)

from html_inspector import validate_and_normalize_url

DEFAULT_URL = "https://quotes.toscrape.com/"
FORM_TARGET_URL = "https://www.selenium.dev/selenium/web/web-form.html"
DUMMY_TEST_PASSWORD = "demo_test_password_123"
FORM_OPTION_MAP: dict[str, str] = {
    "One": "1",
    "Two": "2",
    "Three": "3",
}
SCREENSHOT_DIR = Path(__file__).resolve().parent / "assets" / "screenshots"
QUEUE_POLL_INTERVAL_MS = 100
NAVIGATION_TIMEOUT_MS = 15000
CHROMIUM_INSTALL_CMD = r".\.venv\Scripts\python.exe -m playwright install chromium"


def build_screenshot_path(
    prefix: str = "screenshot", base_dir: Path = SCREENSHOT_DIR
) -> Path:
    """Create the screenshots directory if needed and return a timestamped PNG path."""
    base_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    return base_dir / f"{prefix}_{timestamp}.png"


def format_browser_error(exc: Exception) -> str:
    """Format Playwright and browser errors into beginner-friendly messages."""
    message = str(exc)
    lowered = message.lower()
    if "executable doesn't exist" in lowered or "playwright install" in lowered:
        return (
            "Chromium browser executable was not found.\n\n"
            f"Install it by running:\n{CHROMIUM_INSTALL_CMD}\n\n"
            f"Details: {message}"
        )
    if isinstance(exc, PlaywrightTimeoutError):
        return f"Browser operation timed out: {message}"
    if isinstance(exc, PlaywrightError):
        return f"Playwright browser error: {message}"
    return f"Unexpected browser error: {message}"


class BrowserAutomationTab(ttk.Frame):
    """Dedicated Tkinter tab for controlling Playwright Chromium on a worker thread."""

    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent, padding=16)

        self.command_queue: queue.Queue[tuple[str, dict[str, object]]] = queue.Queue()
        self.result_queue: queue.Queue[tuple[str, str, object]] = queue.Queue()

        self.is_browser_running = False
        self.is_busy = False
        self._stop_polling = False

        self.url_var = tk.StringVar(value=DEFAULT_URL)
        self.headless_var = tk.BooleanVar(value=False)
        self.form_text_var = tk.StringVar(value="Playwright Demo Input")
        self.form_option_var = tk.StringVar(value="Two")
        self.form_result_var = tk.StringVar(value="—")
        self.browser_status_var = tk.StringVar(value="Not Launched")
        self.current_url_var = tk.StringVar(value="—")
        self.page_title_var = tk.StringVar(value="—")
        self.screenshot_path_var = tk.StringVar(value="—")
        self.activity_var = tk.StringVar(
            value="Ready. Launch Chromium or click Run Form Automation."
        )

        self._build_ui()

        self.worker_thread = threading.Thread(
            target=self._worker_loop, name="PlaywrightWorker", daemon=True
        )
        self.worker_thread.start()
        self._update_button_states()
        self.after(QUEUE_POLL_INTERVAL_MS, self._poll_queue)

    def _build_ui(self) -> None:
        """Build the Browser Automation tab UI."""
        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)

        # Header
        header_frame = ttk.Frame(self)
        header_frame.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(
            header_frame,
            text="Browser Automation (Playwright Chromium)",
            style="Header.TLabel",
        ).grid(row=0, column=0, sticky="w")
        ttk.Label(
            header_frame,
            text="Launch Chromium, interact with web forms, extract results, and save screenshots.",
            style="Subheader.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))

        # Controls section
        controls_frame = ttk.LabelFrame(self, text="Browser Controls", padding=12)
        controls_frame.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        controls_frame.columnconfigure(1, weight=1)

        ttk.Label(controls_frame, text="URL:", style="FieldLabel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 10)
        )
        self.url_entry = ttk.Entry(
            controls_frame, textvariable=self.url_var, font=("Segoe UI", 10)
        )
        self.url_entry.grid(row=0, column=1, sticky="ew", padx=(0, 10), pady=(0, 10))
        self.url_entry.bind("<Return>", lambda _event: self.open_website())

        self.headless_check = ttk.Checkbutton(
            controls_frame,
            text="Headless Mode",
            variable=self.headless_var,
        )
        self.headless_check.grid(row=0, column=2, sticky="e", pady=(0, 10))

        buttons_frame = ttk.Frame(controls_frame)
        buttons_frame.grid(row=1, column=0, columnspan=3, sticky="w")

        self.launch_button = ttk.Button(
            buttons_frame, text="Launch Browser", command=self.launch_browser
        )
        self.launch_button.grid(row=0, column=0, padx=(0, 6))

        self.open_button = ttk.Button(
            buttons_frame, text="Open Website", command=self.open_website
        )
        self.open_button.grid(row=0, column=1, padx=(0, 6))

        self.title_button = ttk.Button(
            buttons_frame, text="Extract Page Title", command=self.extract_page_title
        )
        self.title_button.grid(row=0, column=2, padx=(0, 6))

        self.screenshot_button = ttk.Button(
            buttons_frame, text="Take Screenshot", command=self.take_screenshot
        )
        self.screenshot_button.grid(row=0, column=3, padx=(0, 6))

        self.close_button = ttk.Button(
            buttons_frame, text="Close Browser", command=self.close_browser
        )
        self.close_button.grid(row=0, column=4)

        # Form Automation section
        form_frame = ttk.LabelFrame(
            self,
            text=f"Form Automation ({FORM_TARGET_URL})",
            padding=12,
        )
        form_frame.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        form_frame.columnconfigure(1, weight=1)

        ttk.Label(form_frame, text="Test Text:", style="FieldLabel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        self.form_text_entry = ttk.Entry(
            form_frame, textvariable=self.form_text_var, font=("Segoe UI", 10)
        )
        self.form_text_entry.grid(row=0, column=1, sticky="ew", padx=(0, 12), pady=(0, 8))

        ttk.Label(form_frame, text="Select Option:", style="FieldLabel.TLabel").grid(
            row=0, column=2, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        self.form_option_combo = ttk.Combobox(
            form_frame,
            textvariable=self.form_option_var,
            values=list(FORM_OPTION_MAP.keys()),
            state="readonly",
            width=12,
            font=("Segoe UI", 10),
        )
        self.form_option_combo.grid(row=0, column=3, sticky="w", padx=(0, 12), pady=(0, 8))

        self.run_form_button = ttk.Button(
            form_frame,
            text="Run Form Automation",
            command=self.run_form_automation,
        )
        self.run_form_button.grid(row=0, column=4, sticky="e", pady=(0, 8))

        ttk.Label(form_frame, text="Form Result:", style="FieldLabel.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 8)
        )
        ttk.Label(
            form_frame,
            textvariable=self.form_result_var,
            style="Counter.TLabel",
            wraplength=760,
        ).grid(row=1, column=1, columnspan=4, sticky="w")

        # Browser Status & Output section
        output_frame = ttk.LabelFrame(self, text="Browser Session & Output", padding=12)
        output_frame.grid(row=3, column=0, sticky="nsew", pady=(0, 10))
        output_frame.columnconfigure(1, weight=1)

        info_rows = [
            ("Browser Status:", self.browser_status_var),
            ("Current Page URL:", self.current_url_var),
            ("Extracted Page Title:", self.page_title_var),
            ("Saved Screenshot:", self.screenshot_path_var),
        ]
        for row_idx, (label_text, var) in enumerate(info_rows):
            ttk.Label(output_frame, text=label_text, style="FieldLabel.TLabel").grid(
                row=row_idx, column=0, sticky="nw", padx=(0, 12), pady=(0, 8)
            )
            ttk.Label(
                output_frame,
                textvariable=var,
                style="Value.TLabel",
                wraplength=700,
            ).grid(row=row_idx, column=1, sticky="w", pady=(0, 8))

        ttk.Separator(output_frame, orient="horizontal").grid(
            row=len(info_rows), column=0, columnspan=2, sticky="ew", pady=(4, 8)
        )

        ttk.Label(
            output_frame,
            text=f"Setup tip: Install Chromium once using  {CHROMIUM_INSTALL_CMD}",
            style="Subheader.TLabel",
            wraplength=880,
        ).grid(row=len(info_rows) + 1, column=0, columnspan=2, sticky="w")

        # Bottom status bar
        status_frame = ttk.Frame(self)
        status_frame.grid(row=4, column=0, sticky="ew")
        status_frame.columnconfigure(0, weight=1)

        ttk.Label(
            status_frame, textvariable=self.activity_var, style="StatusBar.TLabel"
        ).grid(row=0, column=0, sticky="w")

        self.progress = ttk.Progressbar(status_frame, mode="indeterminate", length=180)
        self.progress.grid(row=0, column=1, sticky="e", padx=(12, 0))

    def launch_browser(self) -> None:
        """Launch Playwright Chromium on the dedicated background thread."""
        if self.is_busy or self.is_browser_running:
            return
        self._send_command(
            "launch",
            {"headless": bool(self.headless_var.get())},
            busy_message="Launching Chromium browser...",
            status_label="Launching...",
        )

    def open_website(self) -> None:
        """Open the URL from the input box in the running Chromium page."""
        if self.is_busy:
            return
        if not self.is_browser_running:
            messagebox.showwarning(
                "Browser Not Running",
                "Please click Launch Browser before opening a website.",
            )
            return

        try:
            url = validate_and_normalize_url(self.url_var.get())
        except ValueError as exc:
            messagebox.showwarning("Invalid URL", str(exc))
            self.url_entry.focus_set()
            return

        self.url_var.set(url)
        self._send_command(
            "open",
            {"url": url},
            busy_message=f"Opening {url} ...",
        )

    def extract_page_title(self) -> None:
        """Read the active page title from Chromium."""
        if self.is_busy:
            return
        if not self.is_browser_running:
            messagebox.showwarning(
                "Browser Not Running",
                "Please launch the browser and open a website first.",
            )
            return
        self._send_command(
            "extract_title",
            {},
            busy_message="Extracting page title...",
        )

    def take_screenshot(self) -> None:
        """Capture a screenshot of the active page into assets/screenshots/."""
        if self.is_busy:
            return
        if not self.is_browser_running:
            messagebox.showwarning(
                "Browser Not Running",
                "Please launch the browser and open a website first.",
            )
            return
        self._send_command(
            "screenshot",
            {},
            busy_message="Capturing screenshot...",
        )

    def close_browser(self) -> None:
        """Close the running Chromium browser safely."""
        if self.is_busy or not self.is_browser_running:
            return
        self._send_command(
            "close",
            {},
            busy_message="Closing Chromium browser...",
            status_label="Closing...",
        )

    def run_form_automation(self) -> None:
        """Run automated form submission on Selenium's web-form page in background."""
        if self.is_busy:
            return

        test_text = self.form_text_var.get().strip()
        if not test_text:
            messagebox.showwarning(
                "Missing Test Text",
                "Please enter test text before running form automation.",
            )
            self.form_text_entry.focus_set()
            return

        option_label = self.form_option_var.get().strip()
        if option_label not in FORM_OPTION_MAP:
            messagebox.showwarning(
                "Invalid Option",
                "Please select a valid dropdown option.",
            )
            self.form_option_combo.focus_set()
            return

        self.form_result_var.set("Running...")
        self._send_command(
            "run_form",
            {
                "headless": bool(self.headless_var.get()),
                "test_text": test_text,
                "option_label": option_label,
                "option_value": FORM_OPTION_MAP[option_label],
            },
            busy_message="Starting form automation workflow...",
        )

    def shutdown(self) -> None:
        """Shut down Playwright cleanly when the application window closes."""
        self._stop_polling = True
        self.command_queue.put(("shutdown", {}))
        if self.worker_thread.is_alive():
            self.worker_thread.join(timeout=5.0)

    def _send_command(
        self,
        action: str,
        payload: dict[str, object],
        busy_message: str,
        status_label: str | None = None,
    ) -> None:
        """Enqueue a browser command and update GUI busy state on the main thread."""
        self.is_busy = True
        if status_label is not None:
            self.browser_status_var.set(status_label)
        self.activity_var.set(busy_message)
        self.progress.start(12)
        self._update_button_states()
        self.command_queue.put((action, payload))

    def _worker_loop(self) -> None:
        """Dedicated single-thread Playwright event loop (never touches Tkinter widgets)."""
        playwright: Playwright | None = None
        browser: Browser | None = None
        context: BrowserContext | None = None
        page: Page | None = None

        def cleanup_playwright() -> None:
            nonlocal playwright, browser, context, page
            for resource in (page, context, browser):
                if resource is not None:
                    try:
                        resource.close()
                    except Exception:
                        pass
            if playwright is not None:
                try:
                    playwright.stop()
                except Exception:
                    pass
            page = None
            context = None
            browser = None
            playwright = None

        def ensure_browser(headless: bool) -> None:
            nonlocal playwright, browser, context, page
            if page is not None and not page.is_closed():
                return
            cleanup_playwright()
            playwright = sync_playwright().start()
            browser = playwright.chromium.launch(headless=headless)
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()

        while True:
            action, payload = self.command_queue.get()
            if action == "shutdown":
                cleanup_playwright()
                return

            try:
                if action == "launch":
                    cleanup_playwright()
                    headless = bool(payload.get("headless", False))
                    ensure_browser(headless)
                    self.result_queue.put(
                        ("launch", "ok", {"headless": headless})
                    )

                elif action == "run_form":
                    headless = bool(payload.get("headless", False))
                    test_text = str(payload["test_text"])
                    option_label = str(payload["option_label"])
                    option_value = str(payload["option_value"])

                    self.result_queue.put(
                        ("form_progress", "ok", {"step": "Launching/opening web-form.html..."})
                    )
                    ensure_browser(headless)
                    assert page is not None

                    page.goto(
                        FORM_TARGET_URL,
                        wait_until="domcontentloaded",
                        timeout=NAVIGATION_TIMEOUT_MS,
                    )

                    self.result_queue.put(
                        (
                            "form_progress",
                            "ok",
                            {"step": f"Filling form text, dummy password, and option '{option_label}'..."},
                        )
                    )
                    page.locator("#my-text-id").fill(test_text)
                    page.locator("input[name='my-password']").fill(DUMMY_TEST_PASSWORD)
                    page.locator("select[name='my-select']").select_option(option_value)

                    self.result_queue.put(
                        (
                            "form_progress",
                            "ok",
                            {"step": "Submitting form and waiting for result page..."},
                        )
                    )
                    page.locator("button[type='submit']").click()
                    page.locator("#message").wait_for(
                        state="visible", timeout=NAVIGATION_TIMEOUT_MS
                    )

                    heading_loc = page.locator("h1").first
                    heading = (
                        heading_loc.inner_text().strip()
                        if heading_loc.count() > 0
                        else "Form submitted"
                    )
                    message_text = page.locator("#message").inner_text().strip()

                    self.result_queue.put(
                        (
                            "form_progress",
                            "ok",
                            {"step": "Saving confirmation page screenshot..."},
                        )
                    )
                    screenshot_path = build_screenshot_path(prefix="form_result")
                    page.screenshot(path=str(screenshot_path), full_page=True)

                    self.result_queue.put(
                        (
                            "run_form",
                            "ok",
                            {
                                "headless": headless,
                                "url": page.url,
                                "title": page.title() or "(No title)",
                                "heading": heading,
                                "message": message_text,
                                "result_text": f"{heading} — {message_text}",
                                "screenshot_path": str(screenshot_path),
                            },
                        )
                    )

                elif action == "open":
                    if page is None or page.is_closed():
                        raise RuntimeError("Browser page is not open.")
                    url = str(payload["url"])
                    response = page.goto(
                        url, wait_until="domcontentloaded", timeout=NAVIGATION_TIMEOUT_MS
                    )
                    status_code = response.status if response is not None else None
                    self.result_queue.put(
                        (
                            "open",
                            "ok",
                            {
                                "url": page.url,
                                "title": page.title() or "(No title)",
                                "status_code": status_code,
                            },
                        )
                    )

                elif action == "extract_title":
                    if page is None or page.is_closed():
                        raise RuntimeError("Browser page is not open.")
                    self.result_queue.put(
                        (
                            "extract_title",
                            "ok",
                            {
                                "url": page.url,
                                "title": page.title() or "(No title)",
                            },
                        )
                    )

                elif action == "screenshot":
                    if page is None or page.is_closed():
                        raise RuntimeError("Browser page is not open.")
                    output_path = build_screenshot_path()
                    page.screenshot(path=str(output_path), full_page=True)
                    self.result_queue.put(
                        (
                            "screenshot",
                            "ok",
                            {"path": str(output_path)},
                        )
                    )

                elif action == "close":
                    cleanup_playwright()
                    self.result_queue.put(("close", "ok", {}))

            except Exception as exc:
                if action == "launch":
                    cleanup_playwright()
                self.result_queue.put((action, "error", format_browser_error(exc)))

    def _poll_queue(self) -> None:
        """Process worker results safely on the Tkinter main thread via after()."""
        if self._stop_polling:
            return

        try:
            while True:
                action, status, payload = self.result_queue.get_nowait()
                if action == "form_progress":
                    step_data: dict[str, object] = payload  # type: ignore[assignment]
                    self.activity_var.set(str(step_data.get("step", "Running...")))
                    continue

                self.is_busy = False
                self.progress.stop()
                if status == "ok":
                    self._handle_success(action, payload)  # type: ignore[arg-type]
                else:
                    self._handle_error(action, str(payload))
                self._update_button_states()
        except queue.Empty:
            pass
        finally:
            if not self._stop_polling:
                self.after(QUEUE_POLL_INTERVAL_MS, self._poll_queue)

    def _handle_success(self, action: str, data: dict[str, object]) -> None:
        """Update GUI labels after a successful Playwright operation."""
        if action == "launch":
            self.is_browser_running = True
            mode_label = "Headless" if data.get("headless") else "Visible"
            self.browser_status_var.set(f"Running (Chromium - {mode_label})")
            self.activity_var.set("Chromium browser launched and ready.")

        elif action == "open":
            url = str(data.get("url", ""))
            title = str(data.get("title", "—"))
            status_code = data.get("status_code")
            self.current_url_var.set(url or "—")
            self.page_title_var.set(title)
            status_suffix = f" (HTTP {status_code})" if status_code is not None else ""
            self.browser_status_var.set(f"Running — Page Loaded{status_suffix}")
            self.activity_var.set(f"Opened {url}{status_suffix}.")
            if isinstance(status_code, int) and status_code >= 400:
                messagebox.showwarning(
                    "HTTP Error Response",
                    f"The page loaded with HTTP status {status_code}.",
                )

        elif action == "extract_title":
            title = str(data.get("title", "—"))
            url = str(data.get("url", ""))
            self.current_url_var.set(url or "—")
            self.page_title_var.set(title)
            self.activity_var.set(f"Extracted page title: {title}")

        elif action == "screenshot":
            saved_path = str(data.get("path", ""))
            self.screenshot_path_var.set(saved_path)
            self.activity_var.set(f"Screenshot saved to {Path(saved_path).name}.")
            messagebox.showinfo(
                "Screenshot Saved",
                f"Screenshot saved successfully to:\n{saved_path}",
            )

        elif action == "close":
            self.is_browser_running = False
            self.browser_status_var.set("Closed")
            self.current_url_var.set("—")
            self.activity_var.set("Chromium browser closed safely.")

        elif action == "run_form":
            self.is_browser_running = True
            mode_label = "Headless" if data.get("headless") else "Visible"
            url = str(data.get("url", ""))
            title = str(data.get("title", "—"))
            result_text = str(data.get("result_text", "—"))
            saved_path = str(data.get("screenshot_path", ""))

            self.browser_status_var.set(
                f"Running (Chromium - {mode_label}) — Form Submitted"
            )
            self.current_url_var.set(url or "—")
            self.page_title_var.set(title)
            self.form_result_var.set(result_text)
            self.screenshot_path_var.set(saved_path)
            self.activity_var.set(
                f"Form automation completed: {result_text} (Screenshot: {Path(saved_path).name})"
            )
            messagebox.showinfo(
                "Form Automation Complete",
                f"Result: {result_text}\n\nScreenshot saved to:\n{saved_path}",
            )

    def _handle_error(self, action: str, error_message: str) -> None:
        """Display Playwright errors safely in GUI labels and messageboxes."""
        if action == "launch":
            self.is_browser_running = False
            self.browser_status_var.set("Launch Failed")
        elif action == "run_form":
            self.form_result_var.set("Failed")
            self.browser_status_var.set("Error")
        else:
            self.browser_status_var.set("Error")
        self.activity_var.set(f"Browser {action} failed.")
        messagebox.showerror("Browser Automation Error", error_message)

    def _update_button_states(self) -> None:
        """Synchronize button enabled/disabled states with busy and browser status."""
        if self.is_busy:
            for btn in (
                self.launch_button,
                self.open_button,
                self.title_button,
                self.screenshot_button,
                self.close_button,
                self.run_form_button,
                self.headless_check,
            ):
                btn.configure(state="disabled")
            return

        self.launch_button.configure(
            state="disabled" if self.is_browser_running else "normal"
        )
        self.headless_check.configure(
            state="disabled" if self.is_browser_running else "normal"
        )
        self.run_form_button.configure(state="normal")
        running_state = "normal" if self.is_browser_running else "disabled"
        self.open_button.configure(state=running_state)
        self.title_button.configure(state=running_state)
        self.screenshot_button.configure(state=running_state)
        self.close_button.configure(state=running_state)
