"""HTML Inspector module - Inspect webpage elements using CSS selectors and BeautifulSoup."""

import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from urllib.parse import urlparse

from bs4 import BeautifulSoup
import requests
from soupsieve import compile as compile_selector
from soupsieve.util import SelectorSyntaxError

DEFAULT_URL = "https://quotes.toscrape.com/"
DEFAULT_SELECTOR = ".quote"
REQUEST_TIMEOUT_SECONDS = 10
QUEUE_POLL_INTERVAL_MS = 100
USER_AGENT = "WebScrapingStudio/1.0"

EXAMPLE_SELECTORS: list[tuple[str, str]] = [
    ("h1", "Main heading"),
    (".quote", "Quote cards"),
    (".author", "Author names"),
    (".text", "Quote text"),
    ("a.tag", "Tag links"),
    ("li.next a", "Next page link"),
]


def validate_and_normalize_url(raw_url: str) -> str:
    """Validate a URL string and add https:// if no scheme was provided."""
    url = raw_url.strip()
    if not url:
        raise ValueError("Please enter a website URL.")

    if "://" not in url:
        url = f"https://{url}"

    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(
            "Please enter a valid HTTP or HTTPS URL (for example, https://quotes.toscrape.com/)."
        )
    return url


def validate_selector(raw_selector: str) -> str:
    """Validate that a CSS selector is non-empty and syntactically valid."""
    selector = raw_selector.strip()
    if not selector:
        raise ValueError(
            "Please enter a CSS selector (for example, h1, .quote, or .author)."
        )
    try:
        compile_selector(selector)
    except (SelectorSyntaxError, NotImplementedError, ValueError) as exc:
        raise ValueError(f"Invalid CSS selector '{selector}': {exc}") from exc
    return selector


def format_request_exception(exc: Exception) -> str:
    """Convert a requests or unexpected exception into a clear user message."""
    if isinstance(exc, requests.exceptions.Timeout):
        return f"The request timed out after {REQUEST_TIMEOUT_SECONDS} seconds."
    if isinstance(exc, requests.exceptions.ConnectionError):
        return (
            "Could not connect to the website. Check the URL or your internet connection."
        )
    if isinstance(exc, requests.exceptions.RequestException):
        return f"HTTP request failed: {exc}"
    return f"Unexpected error: {exc}"


def inspect_html_with_selector(html: str, selector: str) -> dict[str, object]:
    """Parse HTML with BeautifulSoup and extract text and HTML for matching elements."""
    validated_selector = validate_selector(selector)
    soup = BeautifulSoup(html, "html.parser")
    try:
        matches = soup.select(validated_selector)
    except (SelectorSyntaxError, NotImplementedError, ValueError) as exc:
        raise ValueError(f"Invalid CSS selector '{validated_selector}': {exc}") from exc

    text_blocks: list[str] = []
    html_blocks: list[str] = []
    for index, element in enumerate(matches, start=1):
        extracted = element.get_text(" ", strip=True) or "(No visible text)"
        text_blocks.append(f"[{index}] {extracted}")
        html_blocks.append(f"<!-- Element {index} -->\n{element.prettify().strip()}")

    return {
        "count": len(matches),
        "extracted_text": "\n\n".join(text_blocks),
        "matching_html": "\n\n".join(html_blocks),
    }


def fetch_and_inspect(url: str, selector: str) -> dict[str, object]:
    """Fetch a webpage with requests and inspect matching CSS selector elements."""
    headers = {"User-Agent": USER_AGENT}
    response = requests.get(url, timeout=REQUEST_TIMEOUT_SECONDS, headers=headers)
    inspection = inspect_html_with_selector(response.text, selector)
    return {
        "status_code": response.status_code,
        "reason": response.reason or "",
        "url": url,
        "selector": selector,
        **inspection,
    }


class HtmlInspectorTab(ttk.Frame):
    """Dedicated Tkinter tab for inspecting live webpage HTML with CSS selectors."""

    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent, padding=16)

        self.result_queue: queue.Queue[tuple[int, str, object]] = queue.Queue()
        self.active_request_id = 0
        self.is_busy = False

        self.url_var = tk.StringVar(value=DEFAULT_URL)
        self.selector_var = tk.StringVar(value=DEFAULT_SELECTOR)
        self.status_var = tk.StringVar(value="HTTP Status: —")
        self.match_count_var = tk.StringVar(value="Matching Elements: 0")
        self.activity_var = tk.StringVar(
            value="Ready. Enter a URL and CSS selector, then click Inspect Elements."
        )

        self._build_ui()
        self.after(QUEUE_POLL_INTERVAL_MS, self._poll_queue)

    def _build_ui(self) -> None:
        """Build the HTML Inspector inputs, example selectors, and dual output panes."""
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        # Header
        header_frame = ttk.Frame(self)
        header_frame.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(
            header_frame,
            text="HTML & CSS Selector Inspector",
            style="Header.TLabel",
        ).grid(row=0, column=0, sticky="w")
        ttk.Label(
            header_frame,
            text="Test BeautifulSoup CSS selectors against a live webpage to inspect text and HTML.",
            style="Subheader.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))

        # Input & Guidance section
        controls_frame = ttk.LabelFrame(self, text="Target & Selector", padding=12)
        controls_frame.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        controls_frame.columnconfigure(1, weight=1)

        ttk.Label(controls_frame, text="URL:", style="FieldLabel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        self.url_entry = ttk.Entry(
            controls_frame, textvariable=self.url_var, font=("Segoe UI", 10)
        )
        self.url_entry.grid(row=0, column=1, sticky="ew", padx=(0, 8), pady=(0, 8))
        self.url_entry.bind("<Return>", lambda _event: self.start_inspect())

        self.inspect_button = ttk.Button(
            controls_frame, text="Inspect Elements", command=self.start_inspect
        )
        self.inspect_button.grid(row=0, column=2, padx=(0, 6), pady=(0, 8))

        self.clear_button = ttk.Button(
            controls_frame, text="Clear", command=self.clear_fields
        )
        self.clear_button.grid(row=0, column=3, pady=(0, 8))

        ttk.Label(controls_frame, text="CSS Selector:", style="FieldLabel.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        self.selector_entry = ttk.Entry(
            controls_frame, textvariable=self.selector_var, font=("Consolas", 10)
        )
        self.selector_entry.grid(
            row=1, column=1, columnspan=3, sticky="ew", pady=(0, 8)
        )
        self.selector_entry.bind("<Return>", lambda _event: self.start_inspect())

        # Example selector guidance row
        examples_frame = ttk.Frame(controls_frame)
        examples_frame.grid(row=2, column=0, columnspan=4, sticky="ew")

        ttk.Label(
            examples_frame,
            text="Example selectors:",
            style="FieldLabel.TLabel",
        ).pack(side="left", padx=(0, 8))

        for selector_text, description in EXAMPLE_SELECTORS:
            btn = ttk.Button(
                examples_frame,
                text=f"{selector_text} ({description})",
                command=lambda s=selector_text: self._apply_example_selector(s),
            )
            btn.pack(side="left", padx=(0, 6))

        # Summary + Dual Output section
        results_frame = ttk.Frame(self)
        results_frame.grid(row=2, column=0, sticky="nsew", pady=(0, 10))
        results_frame.columnconfigure(0, weight=1)
        results_frame.rowconfigure(1, weight=1)

        summary_bar = ttk.Frame(results_frame)
        summary_bar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        summary_bar.columnconfigure(0, weight=1)

        ttk.Label(
            summary_bar, textvariable=self.status_var, style="Value.TLabel"
        ).grid(row=0, column=0, sticky="w")
        ttk.Label(
            summary_bar, textvariable=self.match_count_var, style="Counter.TLabel"
        ).grid(row=0, column=1, sticky="e")

        paned = ttk.PanedWindow(results_frame, orient="horizontal")
        paned.grid(row=1, column=0, sticky="nsew")

        # Extracted Text pane
        text_frame = ttk.LabelFrame(paned, text="Extracted Text", padding=10)
        text_frame.columnconfigure(0, weight=1)
        text_frame.rowconfigure(0, weight=1)

        self.extracted_text_widget = self._create_scrolled_text(
            text_frame, wrap="word", font=("Segoe UI", 10), horizontal_scroll=False
        )
        paned.add(text_frame, weight=1)

        # Matching HTML pane
        html_frame = ttk.LabelFrame(paned, text="Matching HTML", padding=10)
        html_frame.columnconfigure(0, weight=1)
        html_frame.rowconfigure(0, weight=1)

        self.matching_html_widget = self._create_scrolled_text(
            html_frame, wrap="none", font=("Consolas", 10), horizontal_scroll=True
        )
        paned.add(html_frame, weight=1)

        # Status bar
        status_frame = ttk.Frame(self)
        status_frame.grid(row=3, column=0, sticky="ew")
        status_frame.columnconfigure(0, weight=1)

        ttk.Label(
            status_frame, textvariable=self.activity_var, style="StatusBar.TLabel"
        ).grid(row=0, column=0, sticky="w")

        self.progress = ttk.Progressbar(status_frame, mode="indeterminate", length=180)
        self.progress.grid(row=0, column=1, sticky="e", padx=(12, 0))

    def _create_scrolled_text(
        self,
        parent: ttk.Frame,
        wrap: str,
        font: tuple[str, int],
        horizontal_scroll: bool,
    ) -> tk.Text:
        """Create a read-only tk.Text widget with ttk scrollbars."""
        text_widget = tk.Text(
            parent,
            wrap=wrap,
            font=font,
            state="disabled",
            relief="solid",
            borderwidth=1,
            padx=8,
            pady=8,
        )
        text_widget.grid(row=0, column=0, sticky="nsew")

        vscroll = ttk.Scrollbar(parent, orient="vertical", command=text_widget.yview)
        vscroll.grid(row=0, column=1, sticky="ns")
        text_widget.configure(yscrollcommand=vscroll.set)

        if horizontal_scroll:
            hscroll = ttk.Scrollbar(
                parent, orient="horizontal", command=text_widget.xview
            )
            hscroll.grid(row=1, column=0, sticky="ew")
            text_widget.configure(xscrollcommand=hscroll.set)

        return text_widget

    def _apply_example_selector(self, selector: str) -> None:
        """Fill the CSS selector input with an example selector."""
        self.selector_var.set(selector)
        self.selector_entry.focus_set()

    def start_inspect(self) -> None:
        """Validate inputs and run HTTP fetch + BeautifulSoup select() in background."""
        if self.is_busy:
            return

        try:
            url = validate_and_normalize_url(self.url_var.get())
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

        self.url_var.set(url)
        self.selector_var.set(selector)
        self.active_request_id += 1
        request_id = self.active_request_id

        self._set_loading_state(True, f"Inspecting '{selector}' on {url} ...")
        worker = threading.Thread(
            target=self._inspect_worker,
            args=(request_id, url, selector),
            daemon=True,
        )
        worker.start()

    def _inspect_worker(self, request_id: int, url: str, selector: str) -> None:
        """Background worker that fetches HTML and runs BeautifulSoup select()."""
        try:
            data = fetch_and_inspect(url, selector)
            self.result_queue.put((request_id, "success", data))
        except ValueError as exc:
            self.result_queue.put((request_id, "selector_error", str(exc)))
        except Exception as exc:
            self.result_queue.put((request_id, "error", format_request_exception(exc)))

    def _poll_queue(self) -> None:
        """Poll background inspection results on the Tkinter main thread."""
        try:
            while True:
                request_id, kind, payload = self.result_queue.get_nowait()
                if request_id != self.active_request_id:
                    continue

                self._set_loading_state(False)
                if kind == "success":
                    self._display_result(payload)  # type: ignore[arg-type]
                elif kind == "selector_error":
                    self.activity_var.set("Invalid CSS selector.")
                    messagebox.showwarning("Invalid CSS Selector", str(payload))
                elif kind == "error":
                    self._display_error(str(payload))
        except queue.Empty:
            pass
        finally:
            self.after(QUEUE_POLL_INTERVAL_MS, self._poll_queue)

    def _display_result(self, data: dict[str, object]) -> None:
        """Populate matching count, extracted text, and matching HTML panes."""
        status_code = int(data["status_code"])  # type: ignore[arg-type]
        reason = str(data["reason"])
        status_text = f"{status_code} {reason}".strip()
        count = int(data["count"])  # type: ignore[arg-type]
        selector = str(data["selector"])

        self.status_var.set(f"HTTP Status: {status_text}")
        self.match_count_var.set(f"Matching Elements: {count}")

        extracted_text = str(data["extracted_text"])
        matching_html = str(data["matching_html"])

        if count == 0:
            self._set_text(
                self.extracted_text_widget,
                f"No elements matched selector '{selector}'.",
            )
            self._set_text(
                self.matching_html_widget,
                f"<!-- No elements matched selector '{selector}' -->",
            )
            self.activity_var.set(
                f"Inspected '{selector}' ({status_text}) — 0 matching elements."
            )
        else:
            self._set_text(self.extracted_text_widget, extracted_text)
            self._set_text(self.matching_html_widget, matching_html)
            self.activity_var.set(
                f"Found {count} matching element(s) for '{selector}' ({status_text})."
            )

        if status_code >= 400:
            messagebox.showwarning(
                "HTTP Error Response",
                f"The server responded with HTTP {status_text}.",
            )

    def _display_error(self, message: str) -> None:
        """Show website/network error details cleanly in the GUI."""
        self.status_var.set("HTTP Status: Error")
        self.match_count_var.set("Matching Elements: 0")
        self._set_text(self.extracted_text_widget, "")
        self._set_text(self.matching_html_widget, "")
        self.activity_var.set("Inspection failed.")
        messagebox.showerror("Website Error", message)

    def clear_fields(self) -> None:
        """Reset inspector inputs and clear extracted text/HTML panes."""
        self.active_request_id += 1
        self._set_loading_state(False)
        self.url_var.set(DEFAULT_URL)
        self.selector_var.set(DEFAULT_SELECTOR)
        self.status_var.set("HTTP Status: —")
        self.match_count_var.set("Matching Elements: 0")
        self._set_text(self.extracted_text_widget, "")
        self._set_text(self.matching_html_widget, "")
        self.activity_var.set("Cleared. Ready to inspect elements.")
        self.selector_entry.focus_set()

    def _set_loading_state(self, loading: bool, message: str | None = None) -> None:
        """Toggle busy indicators while inspecting in the background."""
        self.is_busy = loading
        self.inspect_button.configure(state="disabled" if loading else "normal")
        if loading:
            self.progress.start(12)
        else:
            self.progress.stop()
        if message is not None:
            self.activity_var.set(message)

    def _set_text(self, widget: tk.Text, content: str) -> None:
        """Replace content inside a read-only tk.Text widget."""
        widget.configure(state="normal")
        widget.delete("1.0", tk.END)
        if content:
            widget.insert("1.0", content)
        widget.configure(state="disabled")


if __name__ == "__main__":
    root = tk.Tk()
    root.title("HTML Inspector")
    root.geometry("980x700")
    tab = HtmlInspectorTab(root)
    tab.pack(fill="both", expand=True)
    root.mainloop()
