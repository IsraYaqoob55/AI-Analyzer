"""Web Scraping & AI Automation Studio - Modular Tkinter desktop suite."""

from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from urllib.parse import urljoin

from bs4 import BeautifulSoup
import pandas as pd
import requests

from ai_analyzer import AIAnalysisTab, load_groq_api_key
from analytics import DataAnalyticsTab, compute_analytics
from browser_automation import BrowserAutomationTab
from dashboard import HomeDashboardView
import html_inspector
from html_inspector import (
    HtmlInspectorTab,
    format_request_exception,
    validate_and_normalize_url,
)
import monitor
from monitor import WebsiteMonitorTab
from scheduler import SchedulerTab, TaskRunner
from settings_manager import (
    ActivityLogsView,
    AppSettings,
    SettingsView,
    load_app_settings,
)

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
DEFAULT_URL = "https://quotes.toscrape.com/"
HTML_PREVIEW_LIMIT = 1000
REQUEST_TIMEOUT_SECONDS = 10
PAGE_DELAY_SECONDS = 0.4
QUEUE_POLL_INTERVAL_MS = 100
USER_AGENT = "WebScrapingStudio/1.0"
OUTPUT_DIR = Path(__file__).resolve().parent / "output"

EXPORT_SPECS: dict[str, dict[str, object]] = {
    "csv": {
        "label": "CSV",
        "ext": ".csv",
        "filetypes": [("CSV files", "*.csv"), ("All files", "*.*")],
    },
    "excel": {
        "label": "Excel",
        "ext": ".xlsx",
        "filetypes": [("Excel files", "*.xlsx"), ("All files", "*.*")],
    },
    "json": {
        "label": "JSON",
        "ext": ".json",
        "filetypes": [("JSON files", "*.json"), ("All files", "*.*")],
    },
}


class TitleHTMLParser(HTMLParser):
    """Lightweight HTML parser to extract text inside the first <title> tag."""

    def __init__(self) -> None:
        super().__init__()
        self._in_title = False
        self._found_title = False
        self._title_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "title" and not self._found_title:
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "title" and self._in_title:
            self._in_title = False
            self._found_title = True

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_parts.append(data)

    @property
    def title(self) -> str:
        """Return the normalized page title, or an empty string if absent."""
        return " ".join("".join(self._title_parts).split())


def extract_title(html: str) -> str:
    """Extract the <title> text from an HTML string using the standard library."""
    parser = TitleHTMLParser()
    parser.feed(html)
    parser.close()
    return parser.title


def fetch_html_with_session(
    session: requests.Session, url: str
) -> tuple[int, str, str]:
    """Perform an HTTP GET request with a reusable requests.Session."""
    headers = {"User-Agent": USER_AGENT}
    response = session.get(url, timeout=REQUEST_TIMEOUT_SECONDS, headers=headers)
    return response.status_code, (response.reason or ""), response.text


def fetch_html(url: str) -> tuple[int, str, str]:
    """Perform a single HTTP GET request and return (status_code, reason, html_text)."""
    with requests.Session() as session:
        return fetch_html_with_session(session, url)


def fetch_website_data(url: str) -> dict[str, object]:
    """Fetch a webpage and return its status code, reason, title, and HTML preview."""
    status_code, reason, html = fetch_html(url)
    title = extract_title(html) or "(No title found)"
    return {
        "status_code": status_code,
        "reason": reason,
        "title": title,
        "html_preview": html[:HTML_PREVIEW_LIMIT],
        "total_chars": len(html),
    }


def extract_next_page_url(soup: BeautifulSoup, current_url: str) -> str | None:
    """Find and resolve the Next page link from a BeautifulSoup document."""
    next_link = soup.select_one("li.next a[href]") or soup.select_one("a[rel='next'][href]")
    if next_link is None:
        return None
    href = str(next_link.get("href", "")).strip()
    if not href:
        return None
    return urljoin(current_url, href)


def parse_quotes_and_next(
    html: str, current_url: str = ""
) -> tuple[list[dict[str, object]], str | None]:
    """Extract quote dictionaries and the Next page URL from HTML."""
    soup = BeautifulSoup(html, "html.parser")
    records: list[dict[str, object]] = []

    for quote_block in soup.select("div.quote"):
        text_el = quote_block.select_one("span.text")
        author_el = quote_block.select_one("small.author")
        tag_els = quote_block.select("div.tags a.tag") or quote_block.select("a.tag")

        # Skip empty containers that contain none of the expected quote fields.
        if text_el is None and author_el is None and not tag_els:
            continue

        quote_text = text_el.get_text(strip=True) if text_el else "(Missing quote)"
        author_text = author_el.get_text(strip=True) if author_el else "(Unknown author)"
        tags = [tag.get_text(strip=True) for tag in tag_els if tag.get_text(strip=True)]

        records.append(
            {
                "quote": quote_text,
                "author": author_text,
                "tags": tags,
            }
        )

    next_url = extract_next_page_url(soup, current_url) if current_url else None
    return records, next_url


def parse_quotes(html: str) -> list[dict[str, object]]:
    """Extract quotes, authors, and tags from HTML using BeautifulSoup."""
    records, _ = parse_quotes_and_next(html)
    return records


def scrape_quotes_data(url: str) -> dict[str, object]:
    """Fetch a single webpage and extract structured quote records with BeautifulSoup."""
    status_code, reason, html = fetch_html(url)
    title = extract_title(html) or "(No title found)"
    quotes = parse_quotes(html)
    return {
        "status_code": status_code,
        "reason": reason,
        "title": title,
        "quotes": quotes,
    }


def build_default_export_filename(ext: str) -> str:
    """Return a timestamped default filename such as quotes_20261206_120000.csv."""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"quotes_{timestamp}{ext}"


def build_export_dataframe(
    records: list[dict[str, object]], flatten_tags: bool
) -> pd.DataFrame:
    """Convert scraped quote dictionaries into a Pandas DataFrame without mutating input."""
    rows: list[dict[str, object]] = []
    for record in records:
        raw_tags = record.get("tags", [])
        tag_list = (
            [str(tag) for tag in raw_tags]
            if isinstance(raw_tags, (list, tuple))
            else ([str(raw_tags)] if raw_tags else [])
        )
        rows.append(
            {
                "quote": str(record.get("quote", "")),
                "author": str(record.get("author", "")),
                "tags": ", ".join(tag_list) if flatten_tags else tag_list,
            }
        )
    return pd.DataFrame(rows, columns=["quote", "author", "tags"])


def export_records(
    records: list[dict[str, object]], fmt: str, destination: str | Path
) -> Path:
    """Export scraped quote records using Pandas to CSV, Excel XLSX, or JSON."""
    if not records:
        raise ValueError("No scraped records available to export.")
    if fmt not in EXPORT_SPECS:
        raise ValueError(f"Unsupported export format: {fmt}")

    target_path = Path(destination)
    target_path.parent.mkdir(parents=True, exist_ok=True)

    df = build_export_dataframe(records, flatten_tags=(fmt != "json"))
    if fmt == "csv":
        df.to_csv(target_path, index=False, encoding="utf-8-sig")
    elif fmt == "excel":
        df.to_excel(target_path, index=False, engine="openpyxl")
    else:
        df.to_json(target_path, orient="records", indent=2, force_ascii=False)
    return target_path


class WebScrapingStudioApp:
    """Main Tkinter desktop application shell with sidebar navigation."""

    SIDEBAR_BG = "#0F172A"
    SIDEBAR_HOVER = "#1E293B"
    SIDEBAR_ACTIVE = "#2563EB"
    SIDEBAR_FG = "#E2E8F0"

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Web Scraping & AI Automation Studio")
        self.root.geometry("1240x820")
        self.root.minsize(980, 680)
        self._apply_window_icon()

        self.settings = load_app_settings()
        self.result_queue: queue.Queue[tuple[int, str, str, object]] = queue.Queue()
        self.active_request_id = 0
        self.is_busy = False
        self.cancel_event = threading.Event()
        self.scraped_quotes: list[dict[str, object]] = []
        self.pages_scraped = 0

        self.url_var = tk.StringVar(value=self.settings.default_url)
        self.status_code_var = tk.StringVar(value="—")
        self.page_title_var = tk.StringVar(value="—")
        self.current_page_var = tk.StringVar(value="Current Page: 0")
        self.pages_scraped_var = tk.StringVar(value="Pages Scraped: 0")
        self.records_count_var = tk.StringVar(value="Total Records: 0")
        self.activity_var = tk.StringVar(
            value="Ready. Enter a URL and choose Fetch Website, Scrape Quotes, or Scrape All Pages."
        )
        self.global_status_var = tk.StringVar(
            value="Web Scraping & AI Automation Studio ready."
        )

        self.views: dict[str, ttk.Frame] = {}
        self.nav_buttons: dict[str, tk.Button] = {}
        self.current_view_key = "home"

        self._configure_styles()
        self._build_ui()
        self._apply_settings(self.settings, log_event=False)
        self._wire_activity_logging()
        self.show_view("home")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(QUEUE_POLL_INTERVAL_MS, self._poll_queue)

    def _apply_window_icon(self) -> None:
        """Load the desktop application icon from assets/ when available."""
        png_path = ASSETS_DIR / "app_icon.png"
        ico_path = ASSETS_DIR / "app_icon.ico"
        if png_path.exists():
            try:
                self._icon_image = tk.PhotoImage(file=str(png_path))
                self.root.iconphoto(True, self._icon_image)
            except tk.TclError:
                pass
        if ico_path.exists():
            try:
                self.root.iconbitmap(default=str(ico_path))
            except tk.TclError:
                pass

    def _configure_styles(self) -> None:
        """Configure ttk widget styling for a clean desktop appearance."""
        style = ttk.Style(self.root)
        available_themes = style.theme_names()
        if "vista" in available_themes:
            style.theme_use("vista")
        elif "clam" in available_themes:
            style.theme_use("clam")

        style.configure("Header.TLabel", font=("Segoe UI", 16, "bold"))
        style.configure("Subheader.TLabel", font=("Segoe UI", 10), foreground="#555555")
        style.configure("FieldLabel.TLabel", font=("Segoe UI", 10, "bold"))
        style.configure("Value.TLabel", font=("Segoe UI", 10))
        style.configure("Counter.TLabel", font=("Segoe UI", 10, "bold"), foreground="#1F4E79")
        style.configure("StatusBar.TLabel", font=("Segoe UI", 9), foreground="#444444")

    def _build_ui(self) -> None:
        """Build the sidebar navigation shell and integrate all studio modules."""
        self.root.columnconfigure(1, weight=1)
        self.root.rowconfigure(0, weight=1)

        # Left Navigation Sidebar
        sidebar = tk.Frame(self.root, bg=self.SIDEBAR_BG, width=230)
        sidebar.grid(row=0, column=0, sticky="ns")
        sidebar.grid_propagate(False)
        sidebar.columnconfigure(0, weight=1)

        brand_frame = tk.Frame(sidebar, bg=self.SIDEBAR_BG, padx=16, pady=18)
        brand_frame.grid(row=0, column=0, sticky="ew")
        tk.Label(
            brand_frame,
            text="Web Scraping &\nAI Automation Studio",
            bg=self.SIDEBAR_BG,
            fg="#FFFFFF",
            font=("Segoe UI", 12, "bold"),
            justify="left",
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            brand_frame,
            text="Python Desktop Suite",
            bg=self.SIDEBAR_BG,
            fg="#94A3B8",
            font=("Segoe UI", 9),
            anchor="w",
        ).pack(anchor="w", pady=(4, 0))

        tk.Frame(sidebar, bg="#334155", height=1).grid(
            row=1, column=0, sticky="ew", padx=12, pady=(0, 8)
        )

        nav_container = tk.Frame(sidebar, bg=self.SIDEBAR_BG)
        nav_container.grid(row=2, column=0, sticky="nsew", padx=8)
        nav_container.columnconfigure(0, weight=1)
        sidebar.rowconfigure(2, weight=1)

        nav_items = [
            ("home", "Home Dashboard"),
            ("scraper", "Web Scraper"),
            ("inspector", "HTML Inspector"),
            ("browser", "Browser Automation"),
            ("monitor", "Website Monitor"),
            ("scheduler", "Task Scheduler"),
            ("ai", "AI Analysis (Groq)"),
            ("analytics", "Data Analytics"),
            ("logs", "Activity Logs"),
            ("settings", "Settings"),
        ]
        for idx, (key, label) in enumerate(nav_items):
            btn = tk.Button(
                nav_container,
                text=f"  {label}",
                command=lambda k=key: self.show_view(k),
                bg=self.SIDEBAR_BG,
                fg=self.SIDEBAR_FG,
                activebackground=self.SIDEBAR_ACTIVE,
                activeforeground="#FFFFFF",
                relief="flat",
                bd=0,
                anchor="w",
                padx=10,
                pady=8,
                font=("Segoe UI", 10),
                cursor="hand2",
            )
            btn.grid(row=idx, column=0, sticky="ew", pady=2)
            btn.bind("<Enter>", lambda _e, k=key: self._on_nav_hover(k, True))
            btn.bind("<Leave>", lambda _e, k=key: self._on_nav_hover(k, False))
            self.nav_buttons[key] = btn

        tk.Label(
            sidebar,
            text="Tkinter • Playwright • Groq",
            bg=self.SIDEBAR_BG,
            fg="#64748B",
            font=("Segoe UI", 8),
            padx=16,
            pady=12,
        ).grid(row=3, column=0, sticky="sw")

        # Main Content Host + Global Status Bar
        main_area = ttk.Frame(self.root)
        main_area.grid(row=0, column=1, sticky="nsew")
        main_area.columnconfigure(0, weight=1)
        main_area.rowconfigure(0, weight=1)

        self.content_host = ttk.Frame(main_area)
        self.content_host.grid(row=0, column=0, sticky="nsew")
        self.content_host.columnconfigure(0, weight=1)
        self.content_host.rowconfigure(0, weight=1)

        # Global bottom status bar
        global_bar = ttk.Frame(main_area, padding=(16, 6))
        global_bar.grid(row=1, column=0, sticky="ew")
        global_bar.columnconfigure(0, weight=1)
        ttk.Separator(main_area, orient="horizontal").grid(row=1, column=0, sticky="new")
        ttk.Label(
            global_bar,
            textvariable=self.global_status_var,
            style="StatusBar.TLabel",
        ).grid(row=0, column=0, sticky="w", pady=(3, 0))

        # Instantiate views inside content_host
        self.logs_view = ActivityLogsView(self.content_host)
        self.scraper_view = ttk.Frame(self.content_host, padding=16)
        self.scraper_view.columnconfigure(0, weight=1)
        self.scraper_view.rowconfigure(3, weight=1)

        self.inspector_tab = HtmlInspectorTab(self.content_host)
        self.browser_tab = BrowserAutomationTab(self.content_host)
        self.monitor_tab = WebsiteMonitorTab(self.content_host)
        self.scheduler_tab = SchedulerTab(
            self.content_host, task_runners=self._build_scheduled_tasks()
        )
        self.ai_tab = AIAnalysisTab(
            self.content_host,
            records_provider=lambda: list(self.scraped_quotes),
        )
        self.analytics_tab = DataAnalyticsTab(
            self.content_host,
            records_provider=lambda: list(self.scraped_quotes),
        )
        self.settings_view = SettingsView(
            self.content_host,
            settings=self.settings,
            on_apply=self._apply_settings,
        )
        self.home_view = HomeDashboardView(
            self.content_host,
            status_provider=self._get_dashboard_status,
            recent_logs_provider=lambda: list(self.logs_view.entries),
            on_navigate=self.show_view,
        )

        self.views = {
            "home": self.home_view,
            "scraper": self.scraper_view,
            "inspector": self.inspector_tab,
            "browser": self.browser_tab,
            "monitor": self.monitor_tab,
            "scheduler": self.scheduler_tab,
            "ai": self.ai_tab,
            "analytics": self.analytics_tab,
            "logs": self.logs_view,
            "settings": self.settings_view,
        }
        for frame in self.views.values():
            frame.grid(row=0, column=0, sticky="nsew")

        container = self.scraper_view

        # Header
        header_frame = ttk.Frame(container)
        header_frame.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(
            header_frame,
            text="Web Scraper",
            style="Header.TLabel",
        ).grid(row=0, column=0, sticky="w")
        ttk.Label(
            header_frame,
            text="Fetch a webpage, preview its HTML, and scrape single or paginated quotes.",
            style="Subheader.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))

        # URL input section
        url_frame = ttk.LabelFrame(container, text="Target Website", padding=12)
        url_frame.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        url_frame.columnconfigure(1, weight=1)

        ttk.Label(url_frame, text="URL:", style="FieldLabel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 8)
        )
        self.url_entry = ttk.Entry(url_frame, textvariable=self.url_var, font=("Segoe UI", 10))
        self.url_entry.grid(row=0, column=1, sticky="ew", padx=(0, 8))
        self.url_entry.bind("<Return>", lambda _event: self.start_fetch())

        self.fetch_button = ttk.Button(
            url_frame, text="Fetch Website", command=self.start_fetch
        )
        self.fetch_button.grid(row=0, column=2, padx=(0, 6))

        self.scrape_button = ttk.Button(
            url_frame, text="Scrape Quotes", command=self.start_scrape_quotes
        )
        self.scrape_button.grid(row=0, column=3, padx=(0, 6))

        self.scrape_all_button = ttk.Button(
            url_frame, text="Scrape All Pages", command=self.start_scrape_all_pages
        )
        self.scrape_all_button.grid(row=0, column=4, padx=(0, 6))

        self.stop_button = ttk.Button(
            url_frame, text="Stop Scraping", command=self.stop_scraping, state="disabled"
        )
        self.stop_button.grid(row=0, column=5, padx=(0, 6))

        self.clear_button = ttk.Button(
            url_frame, text="Clear", command=self.clear_fields
        )
        self.clear_button.grid(row=0, column=6)

        # Response metadata section
        details_frame = ttk.LabelFrame(container, text="Response Details", padding=12)
        details_frame.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        details_frame.columnconfigure(1, weight=1)

        ttk.Label(
            details_frame, text="HTTP Status Code:", style="FieldLabel.TLabel"
        ).grid(row=0, column=0, sticky="w", padx=(0, 12), pady=(0, 6))
        ttk.Label(
            details_frame, textvariable=self.status_code_var, style="Value.TLabel"
        ).grid(row=0, column=1, sticky="w", pady=(0, 6))

        ttk.Label(
            details_frame, text="Website Title:", style="FieldLabel.TLabel"
        ).grid(row=1, column=0, sticky="nw", padx=(0, 12))
        ttk.Label(
            details_frame,
            textvariable=self.page_title_var,
            style="Value.TLabel",
            wraplength=760,
        ).grid(row=1, column=1, sticky="w")

        # Split pane holding both HTML Preview and Scraped Quotes table
        paned = ttk.PanedWindow(container, orient="vertical")
        paned.grid(row=3, column=0, sticky="nsew", pady=(0, 10))

        # HTML preview section
        preview_frame = ttk.LabelFrame(
            paned,
            text=f"HTML Preview (First {HTML_PREVIEW_LIMIT} Characters)",
            padding=10,
        )
        preview_frame.columnconfigure(0, weight=1)
        preview_frame.rowconfigure(0, weight=1)

        self.html_text = tk.Text(
            preview_frame,
            height=8,
            wrap="word",
            font=("Consolas", 10),
            state="disabled",
            relief="solid",
            borderwidth=1,
            padx=8,
            pady=8,
        )
        self.html_text.grid(row=0, column=0, sticky="nsew")

        html_vscroll = ttk.Scrollbar(
            preview_frame, orient="vertical", command=self.html_text.yview
        )
        html_vscroll.grid(row=0, column=1, sticky="ns")
        self.html_text.configure(yscrollcommand=html_vscroll.set)
        paned.add(preview_frame, weight=1)

        # Scraped Quotes Treeview section
        quotes_frame = ttk.LabelFrame(paned, text="Scraped Quotes", padding=10)
        quotes_frame.columnconfigure(0, weight=1)
        quotes_frame.rowconfigure(1, weight=1)

        quotes_toolbar = ttk.Frame(quotes_frame)
        quotes_toolbar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        quotes_toolbar.columnconfigure(0, weight=1)

        ttk.Label(
            quotes_toolbar,
            text="Extracted quotes, authors, and tags:",
            style="Subheader.TLabel",
        ).grid(row=0, column=0, sticky="w")

        counters_frame = ttk.Frame(quotes_toolbar)
        counters_frame.grid(row=0, column=1, sticky="e")

        ttk.Label(
            counters_frame,
            textvariable=self.current_page_var,
            style="Counter.TLabel",
        ).grid(row=0, column=0, padx=(0, 14))
        ttk.Label(
            counters_frame,
            textvariable=self.pages_scraped_var,
            style="Counter.TLabel",
        ).grid(row=0, column=1, padx=(0, 14))
        ttk.Label(
            counters_frame,
            textvariable=self.records_count_var,
            style="Counter.TLabel",
        ).grid(row=0, column=2)

        self.quotes_tree = ttk.Treeview(
            quotes_frame,
            columns=("quote", "author", "tags"),
            show="headings",
            height=10,
        )
        self.quotes_tree.heading("quote", text="Quote")
        self.quotes_tree.heading("author", text="Author")
        self.quotes_tree.heading("tags", text="Tags")

        self.quotes_tree.column("quote", width=520, minwidth=220, stretch=True)
        self.quotes_tree.column("author", width=160, minwidth=110, stretch=False)
        self.quotes_tree.column("tags", width=260, minwidth=140, stretch=True)

        self.quotes_tree.grid(row=1, column=0, sticky="nsew")

        tree_vscroll = ttk.Scrollbar(
            quotes_frame, orient="vertical", command=self.quotes_tree.yview
        )
        tree_vscroll.grid(row=1, column=1, sticky="ns")

        tree_hscroll = ttk.Scrollbar(
            quotes_frame, orient="horizontal", command=self.quotes_tree.xview
        )
        tree_hscroll.grid(row=2, column=0, sticky="ew")

        self.quotes_tree.configure(
            yscrollcommand=tree_vscroll.set,
            xscrollcommand=tree_hscroll.set,
        )

        export_toolbar = ttk.Frame(quotes_frame)
        export_toolbar.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        export_toolbar.columnconfigure(0, weight=1)

        ttk.Label(
            export_toolbar,
            text="Export collected quotes:",
            style="Subheader.TLabel",
        ).grid(row=0, column=0, sticky="w")

        export_buttons = ttk.Frame(export_toolbar)
        export_buttons.grid(row=0, column=1, sticky="e")

        self.export_csv_button = ttk.Button(
            export_buttons, text="Export CSV", command=self.export_csv
        )
        self.export_csv_button.grid(row=0, column=0, padx=(0, 6))

        self.export_excel_button = ttk.Button(
            export_buttons, text="Export Excel", command=self.export_excel
        )
        self.export_excel_button.grid(row=0, column=1, padx=(0, 6))

        self.export_json_button = ttk.Button(
            export_buttons, text="Export JSON", command=self.export_json
        )
        self.export_json_button.grid(row=0, column=2)

        paned.add(quotes_frame, weight=2)

        # Status bar with loading/progress indicator
        status_frame = ttk.Frame(container)
        status_frame.grid(row=4, column=0, sticky="ew")
        status_frame.columnconfigure(0, weight=1)

        ttk.Label(
            status_frame, textvariable=self.activity_var, style="StatusBar.TLabel"
        ).grid(row=0, column=0, sticky="w")

        self.progress = ttk.Progressbar(status_frame, mode="indeterminate", length=180)
        self.progress.grid(row=0, column=1, sticky="e", padx=(12, 0))

    def start_fetch(self) -> None:
        """Start fetching HTML metadata and preview on a background thread."""
        self._start_background_task("fetch")

    def start_scrape_quotes(self) -> None:
        """Start scraping a single page of quotes on a background thread."""
        self._start_background_task("scrape")

    def start_scrape_all_pages(self) -> None:
        """Start paginated scraping across all available pages on a background thread."""
        self._start_background_task("scrape_all")

    def stop_scraping(self) -> None:
        """Signal the active background scraper to stop safely."""
        if not self.is_busy:
            return
        self.cancel_event.set()
        self.stop_button.configure(state="disabled")
        self.activity_var.set("Stopping scraping...")

    def _start_background_task(self, mode: str) -> None:
        """Validate the URL and dispatch a worker thread for fetch, scrape, or scrape_all."""
        if self.is_busy:
            return

        try:
            url = validate_and_normalize_url(self.url_var.get())
        except ValueError as exc:
            messagebox.showwarning("Invalid URL", str(exc))
            self.url_entry.focus_set()
            return

        self.url_var.set(url)
        self.active_request_id += 1
        request_id = self.active_request_id
        self.cancel_event.clear()

        if mode == "scrape_all":
            self._reset_quotes_view()
            status_message = f"Starting paginated scrape from {url} ..."
        elif mode == "scrape":
            status_message = f"Scraping quotes from {url} ..."
        else:
            status_message = f"Fetching {url} ..."

        self._set_loading_state(True, status_message, allow_stop=(mode == "scrape_all"))

        target = self._scrape_all_worker if mode == "scrape_all" else self._request_worker
        args = (request_id, url) if mode == "scrape_all" else (request_id, url, mode)
        worker = threading.Thread(target=target, args=args, daemon=True)
        worker.start()

    def _request_worker(self, request_id: int, url: str, mode: str) -> None:
        """Execute single-page network I/O in a background thread."""
        try:
            data = fetch_website_data(url) if mode == "fetch" else scrape_quotes_data(url)
            self.result_queue.put((request_id, mode, "success", data))
        except Exception as exc:
            self.result_queue.put((request_id, mode, "error", format_request_exception(exc)))

    def _scrape_all_worker(self, request_id: int, start_url: str) -> None:
        """Follow Next page links with requests.Session() until exhausted or cancelled."""
        current_url: str | None = start_url
        visited_urls: set[str] = set()
        page_number = 0

        try:
            with requests.Session() as session:
                while current_url and current_url not in visited_urls:
                    if self.cancel_event.is_set():
                        self.result_queue.put((request_id, "scrape_all", "cancelled", page_number))
                        return

                    visited_urls.add(current_url)
                    page_number += 1
                    self.result_queue.put(
                        (
                            request_id,
                            "scrape_all",
                            "fetching_page",
                            {"page_number": page_number, "url": current_url},
                        )
                    )

                    status_code, reason, html = fetch_html_with_session(session, current_url)
                    title = extract_title(html) or "(No title found)"

                    if status_code >= 400:
                        self.result_queue.put(
                            (
                                request_id,
                                "scrape_all",
                                "http_error",
                                {
                                    "page_number": page_number,
                                    "status_code": status_code,
                                    "reason": reason,
                                    "title": title,
                                },
                            )
                        )
                        return

                    page_quotes, next_url = parse_quotes_and_next(html, current_url)
                    self.result_queue.put(
                        (
                            request_id,
                            "scrape_all",
                            "page_done",
                            {
                                "page_number": page_number,
                                "status_code": status_code,
                                "reason": reason,
                                "title": title,
                                "quotes": page_quotes,
                            },
                        )
                    )

                    if self.cancel_event.is_set():
                        self.result_queue.put((request_id, "scrape_all", "cancelled", page_number))
                        return

                    if not next_url or next_url in visited_urls:
                        break

                    current_url = next_url
                    # Interruptible delay so Stop Scraping takes effect immediately.
                    if self.cancel_event.wait(PAGE_DELAY_SECONDS):
                        self.result_queue.put((request_id, "scrape_all", "cancelled", page_number))
                        return

            self.result_queue.put((request_id, "scrape_all", "all_done", page_number))
        except Exception as exc:
            self.result_queue.put(
                (request_id, "scrape_all", "error", format_request_exception(exc))
            )

    def _poll_queue(self) -> None:
        """Check the thread-safe queue periodically and update GUI widgets on main thread."""
        try:
            while True:
                request_id, mode, kind, payload = self.result_queue.get_nowait()
                if request_id != self.active_request_id:
                    continue

                if mode == "scrape_all":
                    self._handle_scrape_all_event(kind, payload)
                    continue

                self._set_loading_state(False)
                if kind == "success":
                    data: dict[str, object] = payload  # type: ignore[assignment]
                    if mode == "fetch":
                        self._display_fetch_result(data)
                    else:
                        self._display_scrape_result(data)
                elif kind == "error":
                    self._display_error(str(payload))
        except queue.Empty:
            pass
        finally:
            self.root.after(QUEUE_POLL_INTERVAL_MS, self._poll_queue)

    def _handle_scrape_all_event(self, kind: str, payload: object) -> None:
        """Process incremental progress and completion events for paginated scraping."""
        if kind == "fetching_page":
            info: dict[str, object] = payload  # type: ignore[assignment]
            page_num = int(info["page_number"])  # type: ignore[arg-type]
            self.current_page_var.set(f"Current Page: {page_num}")
            self.activity_var.set(f"Scraping page {page_num}: {info['url']} ...")
            return

        if kind == "page_done":
            page_data: dict[str, object] = payload  # type: ignore[assignment]
            page_num = int(page_data["page_number"])  # type: ignore[arg-type]
            self._display_metadata(page_data)
            quotes: list[dict[str, object]] = page_data["quotes"]  # type: ignore[assignment]
            self._append_quotes_to_table(quotes)
            self.pages_scraped = page_num
            self.pages_scraped_var.set(f"Pages Scraped: {self.pages_scraped}")
            self.activity_var.set(
                f"Scraped page {page_num} ({len(self.scraped_quotes)} total records so far)..."
            )
            return

        self._set_loading_state(False)

        if kind == "all_done":
            total_pages = int(payload)  # type: ignore[arg-type]
            total_records = len(self.scraped_quotes)
            self.activity_var.set(
                f"Completed! Scraped {total_records} record(s) across {total_pages} page(s)."
            )
            if total_records == 0:
                messagebox.showinfo(
                    "No Quotes Found",
                    "Finished scraping, but no quote elements were found.",
                )
        elif kind == "cancelled":
            self.activity_var.set(
                f"Stopped by user. Collected {len(self.scraped_quotes)} record(s) across {self.pages_scraped} page(s)."
            )
        elif kind == "http_error":
            err_data: dict[str, object] = payload  # type: ignore[assignment]
            _, status_text = self._display_metadata(err_data)
            page_num = int(err_data["page_number"])  # type: ignore[arg-type]
            self.activity_var.set(
                f"Stopped on page {page_num} due to HTTP {status_text}."
            )
            messagebox.showwarning(
                "HTTP Error Response",
                f"Page {page_num} returned HTTP {status_text}.",
            )
        elif kind == "error":
            self._display_error(str(payload))

    def _display_metadata(self, data: dict[str, object]) -> tuple[int, str]:
        """Update HTTP status code and website title labels and return (code, text)."""
        status_code = int(data["status_code"])  # type: ignore[arg-type]
        reason = str(data["reason"])
        status_text = f"{status_code} {reason}".strip()

        self.status_code_var.set(status_text)
        self.page_title_var.set(str(data["title"]))
        return status_code, status_text

    def _display_fetch_result(self, data: dict[str, object]) -> None:
        """Populate status code, title, and HTML preview after Fetch Website."""
        status_code, status_text = self._display_metadata(data)
        self._set_html_text(str(data["html_preview"]))

        total_chars = int(data["total_chars"])  # type: ignore[arg-type]
        shown_chars = min(total_chars, HTML_PREVIEW_LIMIT)
        self.activity_var.set(
            f"Fetched {status_text} — showing {shown_chars} of {total_chars} HTML characters."
        )

        if status_code >= 400:
            messagebox.showwarning(
                "HTTP Error Response",
                f"The server responded with HTTP {status_text}.",
            )

    def _display_scrape_result(self, data: dict[str, object]) -> None:
        """Populate the Treeview table and counters after single-page Scrape Quotes."""
        status_code, status_text = self._display_metadata(data)
        quotes: list[dict[str, object]] = data["quotes"]  # type: ignore[assignment]
        self._reset_quotes_view()
        self._append_quotes_to_table(quotes)

        if status_code >= 400:
            self.activity_var.set(f"Scraping failed with HTTP {status_text}.")
            messagebox.showwarning(
                "HTTP Error Response",
                f"The server responded with HTTP {status_text}.",
            )
            return

        self.pages_scraped = 1
        self.current_page_var.set("Current Page: 1")
        self.pages_scraped_var.set("Pages Scraped: 1")

        if not quotes:
            self.activity_var.set(
                f"Scraped {status_text} — no quotes found on this page."
            )
            messagebox.showinfo(
                "No Quotes Found",
                "The page loaded successfully, but no quote elements were found.",
            )
            return

        self.activity_var.set(
            f"Scraped {len(quotes)} quote(s) successfully ({status_text})."
        )

    def _reset_quotes_view(self) -> None:
        """Clear stored quote dictionaries, Treeview rows, and page/record counters."""
        self.scraped_quotes = []
        self.pages_scraped = 0
        for item_id in self.quotes_tree.get_children():
            self.quotes_tree.delete(item_id)
        self.current_page_var.set("Current Page: 0")
        self.pages_scraped_var.set("Pages Scraped: 0")
        self.records_count_var.set("Total Records: 0")
        if hasattr(self, "analytics_tab"):
            self.analytics_tab.refresh_analytics()

    def _append_quotes_to_table(self, quotes: list[dict[str, object]]) -> None:
        """Append new quote dictionaries to storage and insert them into ttk.Treeview."""
        self.scraped_quotes.extend(quotes)
        for record in quotes:
            tags_list = record.get("tags", [])
            tags_text = ", ".join(tags_list) if tags_list else "(No tags)"  # type: ignore[arg-type]
            self.quotes_tree.insert(
                "",
                tk.END,
                values=(
                    str(record.get("quote", "")),
                    str(record.get("author", "")),
                    tags_text,
                ),
            )
        self.records_count_var.set(f"Total Records: {len(self.scraped_quotes)}")
        if hasattr(self, "analytics_tab"):
            self.analytics_tab.refresh_analytics()

    def _display_error(self, message: str) -> None:
        """Display request errors in the GUI status bar and an error dialog."""
        self.status_code_var.set("Error")
        if self.pages_scraped == 0:
            self.page_title_var.set("—")
        self.activity_var.set("Request failed.")
        messagebox.showerror("Request Error", message)

    def clear_fields(self) -> None:
        """Cancel any active task, reset output fields, and restore the default URL."""
        self.cancel_event.set()
        self.active_request_id += 1
        self._set_loading_state(False)
        self.url_var.set(DEFAULT_URL)
        self.status_code_var.set("—")
        self.page_title_var.set("—")
        self._set_html_text("")
        self._reset_quotes_view()
        self.activity_var.set("Cleared. Ready to fetch or scrape a website.")
        self.url_entry.focus_set()

    def export_csv(self) -> None:
        """Export scraped quote records to a CSV file."""
        self._export_data("csv")

    def export_excel(self) -> None:
        """Export scraped quote records to an Excel XLSX file."""
        self._export_data("excel")

    def export_json(self) -> None:
        """Export scraped quote records to a JSON file."""
        self._export_data("json")

    def _export_data(self, fmt: str) -> None:
        """Prompt for a save path in output/ and export scraped records via Pandas."""
        if not self.scraped_quotes:
            messagebox.showwarning(
                "No Data to Export",
                "There are no scraped quotes to export. Scrape quotes first.",
            )
            return

        spec = EXPORT_SPECS[fmt]
        label = str(spec["label"])
        ext = str(spec["ext"])
        filetypes = spec["filetypes"]  # type: ignore[assignment]

        try:
            OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            default_name = build_default_export_filename(ext)
            file_path = filedialog.asksaveasfilename(
                title=f"Export Quotes as {label}",
                initialdir=str(OUTPUT_DIR),
                initialfile=default_name,
                defaultextension=ext,
                filetypes=filetypes,
            )
            if not file_path:
                self.activity_var.set(f"{label} export cancelled.")
                return

            saved_path = export_records(self.scraped_quotes, fmt, file_path)
            self.activity_var.set(
                f"Exported {len(self.scraped_quotes)} record(s) to {saved_path.name}."
            )
            messagebox.showinfo(
                "Export Successful",
                f"Successfully exported {len(self.scraped_quotes)} record(s) to:\n{saved_path}",
            )
        except Exception as exc:
            self.activity_var.set(f"{label} export failed.")
            messagebox.showerror(
                "Export Error",
                f"Could not export data to {label}:\n{exc}",
            )

    def _set_loading_state(
        self, loading: bool, message: str | None = None, allow_stop: bool = False
    ) -> None:
        """Toggle busy indicators and button states while a background request is active."""
        self.is_busy = loading
        action_state = "disabled" if loading else "normal"
        self.fetch_button.configure(state=action_state)
        self.scrape_button.configure(state=action_state)
        self.scrape_all_button.configure(state=action_state)
        self.export_csv_button.configure(state=action_state)
        self.export_excel_button.configure(state=action_state)
        self.export_json_button.configure(state=action_state)
        self.stop_button.configure(state="normal" if (loading and allow_stop) else "disabled")

        if loading:
            self.progress.start(12)
        else:
            self.progress.stop()
        if message is not None:
            self.activity_var.set(message)

    def _set_html_text(self, content: str) -> None:
        """Replace the contents of the read-only HTML preview widget."""
        self.html_text.configure(state="normal")
        self.html_text.delete("1.0", tk.END)
        if content:
            self.html_text.insert("1.0", content)
        self.html_text.configure(state="disabled")

    def _on_nav_hover(self, key: str, entering: bool) -> None:
        """Highlight inactive sidebar buttons on hover."""
        if key == self.current_view_key:
            return
        btn = self.nav_buttons.get(key)
        if btn is not None:
            btn.configure(bg=self.SIDEBAR_HOVER if entering else self.SIDEBAR_BG)

    def show_view(self, key: str) -> None:
        """Raise the selected sidebar module view and refresh context-aware panels."""
        frame = self.views.get(key)
        if frame is None:
            return
        self.current_view_key = key
        for btn_key, btn in self.nav_buttons.items():
            is_active = btn_key == key
            btn.configure(
                bg=self.SIDEBAR_ACTIVE if is_active else self.SIDEBAR_BG,
                fg="#FFFFFF" if is_active else self.SIDEBAR_FG,
                font=("Segoe UI", 10, "bold") if is_active else ("Segoe UI", 10),
            )
        if key == "home":
            self.home_view.refresh_dashboard()
        elif key == "ai":
            self.ai_tab.refresh_record_count()
        elif key == "analytics":
            self.analytics_tab.refresh_analytics()
        elif key == "settings":
            self.settings_view.refresh_env_status()
        frame.tkraise()

    def _wire_activity_logging(self) -> None:
        """Mirror module status StringVars to the global status bar and Activity Logs."""
        watched: list[tuple[str, tk.StringVar]] = [
            ("Web Scraper", self.activity_var),
            ("HTML Inspector", self.inspector_tab.activity_var),
            ("Browser Automation", self.browser_tab.activity_var),
            ("Website Monitor", self.monitor_tab.activity_var),
            ("Task Scheduler", self.scheduler_tab.activity_var),
            ("AI Analysis", self.ai_tab.activity_var),
            ("Data Analytics", self.analytics_tab.status_var),
            ("Settings", self.settings_view.status_var),
        ]
        for source, var in watched:
            var.trace_add(
                "write",
                lambda *_args, s=source, v=var: self._on_module_status(s, v.get()),
            )
        self.logs_view.record_event(
            "Studio", "Web Scraping & AI Automation Studio initialized."
        )

    def _on_module_status(self, source: str, message: str) -> None:
        """Update global status bar and activity logs from main-thread StringVar traces."""
        clean = message.strip()
        if not clean:
            return
        self.global_status_var.set(f"[{source}] {clean}")
        self.logs_view.record_event(source, clean)
        if self.current_view_key == "home":
            self.home_view.refresh_dashboard()

    def _get_dashboard_status(self) -> dict[str, str]:
        """Collect live summary metrics for the Home Dashboard cards."""
        stats = compute_analytics(self.scraped_quotes)
        has_key = bool(load_groq_api_key())
        return {
            "records": str(stats["total_records"]),
            "authors": str(stats["unique_authors"]),
            "ai": "Groq Ready" if has_key else "GROQ_API_KEY Not Set",
            "browser": self.browser_tab.browser_status_var.get(),
            "monitor": self.monitor_tab.change_status_var.get(),
            "scheduler": self.scheduler_tab.status_var.get(),
        }

    def _apply_settings(
        self, settings: AppSettings, log_event: bool = True
    ) -> None:
        """Propagate saved AppSettings across modules."""
        global DEFAULT_URL, REQUEST_TIMEOUT_SECONDS, PAGE_DELAY_SECONDS
        self.settings = settings
        DEFAULT_URL = settings.default_url
        REQUEST_TIMEOUT_SECONDS = settings.request_timeout_seconds
        PAGE_DELAY_SECONDS = settings.page_delay_seconds
        html_inspector.REQUEST_TIMEOUT_SECONDS = settings.request_timeout_seconds
        monitor.REQUEST_TIMEOUT_SECONDS = settings.request_timeout_seconds

        if not self.is_busy:
            self.url_var.set(settings.default_url)
        if not self.inspector_tab.is_busy:
            self.inspector_tab.url_var.set(settings.default_url)
        if not self.browser_tab.is_busy and not self.browser_tab.is_browser_running:
            self.browser_tab.url_var.set(settings.default_url)
            self.browser_tab.headless_var.set(settings.headless_browser)
        if not self.monitor_tab.is_monitoring:
            self.monitor_tab.interval_var.set(str(settings.monitor_interval_seconds))
        if not self.scheduler_tab.is_running:
            self.scheduler_tab.interval_var.set(str(settings.scheduler_interval_minutes))
        if not self.ai_tab.is_busy:
            self.ai_tab.model_var.set(settings.groq_model)

        if log_event:
            self.logs_view.record_event(
                "Settings",
                f"Applied settings (timeout={settings.request_timeout_seconds}s, "
                f"delay={settings.page_delay_seconds}s, model={settings.groq_model}).",
            )

    def _build_scheduled_tasks(self) -> dict[str, TaskRunner]:
        """Create thread-safe wrappers for existing scraping tasks."""

        def run_fetch_website() -> str:
            data = fetch_website_data(DEFAULT_URL)
            status_code = int(data["status_code"])  # type: ignore[arg-type]
            if status_code >= 400:
                raise RuntimeError(f"HTTP {status_code} {data['reason']}")
            return f"HTTP {status_code} {data['reason']} — Title: {data['title']}"

        def run_scrape_single_page() -> str:
            data = scrape_quotes_data(DEFAULT_URL)
            status_code = int(data["status_code"])  # type: ignore[arg-type]
            if status_code >= 400:
                raise RuntimeError(f"HTTP {status_code} {data['reason']}")
            quotes: list[dict[str, object]] = data["quotes"]  # type: ignore[assignment]
            filename = f"scheduled_{build_default_export_filename('.csv')}"
            saved = export_records(quotes, "csv", OUTPUT_DIR / filename)
            return f"Scraped {len(quotes)} quote(s) -> {saved.name}"

        def run_scrape_all_pages() -> str:
            all_quotes: list[dict[str, object]] = []
            visited: set[str] = set()
            current_url: str | None = DEFAULT_URL
            pages = 0
            with requests.Session() as session:
                while current_url and current_url not in visited:
                    visited.add(current_url)
                    pages += 1
                    status_code, reason, html = fetch_html_with_session(
                        session, current_url
                    )
                    if status_code >= 400:
                        raise RuntimeError(
                            f"Page {pages} returned HTTP {status_code} {reason}"
                        )
                    page_quotes, next_url = parse_quotes_and_next(html, current_url)
                    all_quotes.extend(page_quotes)
                    current_url = next_url
            filename = f"scheduled_all_{build_default_export_filename('.json')}"
            saved = export_records(all_quotes, "json", OUTPUT_DIR / filename)
            return f"Scraped {len(all_quotes)} quote(s) across {pages} page(s) -> {saved.name}"

        return {
            "Scrape Quotes (First Page -> CSV)": run_scrape_single_page,
            "Scrape All Pages (Paginated -> JSON)": run_scrape_all_pages,
            "Fetch Website Metadata (Quotes Home)": run_fetch_website,
        }

    def _on_close(self) -> None:
        """Cancel active tasks, close Playwright safely, and destroy the window."""
        self.cancel_event.set()
        self.scheduler_tab.shutdown()
        self.monitor_tab.shutdown()
        self.browser_tab.shutdown()
        self.root.destroy()


def main() -> None:
    """Launch the Web Scraping Studio desktop application."""
    root = tk.Tk()
    WebScrapingStudioApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
