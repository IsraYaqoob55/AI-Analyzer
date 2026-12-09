"""Home Dashboard module - Overview metrics, module cards, and recent activity."""

from collections.abc import Callable
import tkinter as tk
from tkinter import ttk


class HomeDashboardView(ttk.Frame):
    """Landing dashboard summarizing live studio status and providing quick navigation."""

    def __init__(
        self,
        parent: tk.Misc,
        status_provider: Callable[[], dict[str, str]],
        recent_logs_provider: Callable[[], list[tuple[str, str, str]]],
        on_navigate: Callable[[str], None],
    ) -> None:
        super().__init__(parent, padding=20)
        self.status_provider = status_provider
        self.recent_logs_provider = recent_logs_provider
        self.on_navigate = on_navigate

        self.kpi_vars: dict[str, tk.StringVar] = {
            "records": tk.StringVar(value="0"),
            "authors": tk.StringVar(value="0"),
            "browser": tk.StringVar(value="Not Launched"),
            "monitor": tk.StringVar(value="IDLE"),
            "scheduler": tk.StringVar(value="IDLE"),
            "ai": tk.StringVar(value="Ready"),
        }

        self._build_ui()
        self.refresh_dashboard()

    def _build_ui(self) -> None:
        """Build the Home Dashboard banner, KPI cards, module launcher grid, and feed."""
        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)

        # Welcome Banner
        banner = ttk.Frame(self)
        banner.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        banner.columnconfigure(0, weight=1)

        ttk.Label(
            banner,
            text="Web Scraping & AI Automation Studio",
            style="Header.TLabel",
        ).grid(row=0, column=0, sticky="w")
        ttk.Label(
            banner,
            text=(
                "Unified desktop workspace for web scraping, CSS element inspection, Playwright browser "
                "automation, change monitoring, scheduling, Groq AI analysis, and data visualization."
            ),
            style="Subheader.TLabel",
            wraplength=820,
        ).grid(row=1, column=0, sticky="w", pady=(3, 0))

        ttk.Button(
            banner,
            text="Refresh Dashboard",
            command=self.refresh_dashboard,
        ).grid(row=0, column=1, rowspan=2, sticky="e")

        # Live Status KPI Grid (2 rows x 3 cols)
        kpi_grid = ttk.Frame(self)
        kpi_grid.grid(row=1, column=0, sticky="ew", pady=(0, 14))
        for col in range(3):
            kpi_grid.columnconfigure(col, weight=1)

        kpi_specs = [
            (0, 0, "Scraped Records", "records"),
            (0, 1, "Unique Authors", "authors"),
            (0, 2, "Groq AI Status", "ai"),
            (1, 0, "Browser Automation", "browser"),
            (1, 1, "Website Monitor", "monitor"),
            (1, 2, "Task Scheduler", "scheduler"),
        ]
        for row, col, title, key in kpi_specs:
            card = ttk.LabelFrame(kpi_grid, text=title, padding=10)
            card.grid(row=row, column=col, sticky="nsew", padx=4, pady=4)
            card.columnconfigure(0, weight=1)
            ttk.Label(
                card,
                textvariable=self.kpi_vars[key],
                font=("Segoe UI", 12, "bold"),
                foreground="#1F4E79",
                wraplength=240,
            ).grid(row=0, column=0, sticky="w")

        # Module Quick-Launch Grid
        modules_frame = ttk.LabelFrame(self, text="Studio Modules", padding=12)
        modules_frame.grid(row=2, column=0, sticky="ew", pady=(0, 14))
        for col in range(4):
            modules_frame.columnconfigure(col, weight=1)

        module_cards = [
            ("Web Scraper", "Fetch HTML, scrape pages, export CSV/Excel/JSON", "scraper"),
            ("HTML Inspector", "Test CSS selectors with BeautifulSoup select()", "inspector"),
            ("Browser Automation", "Control Chromium & automate web forms", "browser"),
            ("Website Monitor", "Detect page changes & log history", "monitor"),
            ("Task Scheduler", "Run scraping tasks every N minutes", "scheduler"),
            ("AI Analysis", "Summarize, categorize & query with Groq AI", "ai"),
            ("Data Analytics", "Pandas metrics & Matplotlib charts", "analytics"),
            ("Settings", "Configure defaults, timeouts & models", "settings"),
        ]
        for idx, (title, desc, target) in enumerate(module_cards):
            r, c = divmod(idx, 4)
            box = ttk.Frame(modules_frame, padding=6)
            box.grid(row=r, column=c, sticky="nsew", padx=4, pady=4)
            box.columnconfigure(0, weight=1)
            ttk.Button(
                box,
                text=title,
                command=lambda key=target: self.on_navigate(key),
            ).grid(row=0, column=0, sticky="ew")
            ttk.Label(
                box,
                text=desc,
                style="StatusBar.TLabel",
                wraplength=190,
            ).grid(row=1, column=0, sticky="w", pady=(3, 0))

        # Recent Activity Feed
        activity_frame = ttk.LabelFrame(self, text="Recent Studio Activity", padding=10)
        activity_frame.grid(row=3, column=0, sticky="nsew")
        activity_frame.columnconfigure(0, weight=1)
        activity_frame.rowconfigure(0, weight=1)

        self.recent_tree = ttk.Treeview(
            activity_frame,
            columns=("timestamp", "source", "message"),
            show="headings",
            height=6,
        )
        self.recent_tree.heading("timestamp", text="Timestamp")
        self.recent_tree.heading("source", text="Module")
        self.recent_tree.heading("message", text="Recent Event")
        self.recent_tree.column("timestamp", width=155, minwidth=120, stretch=False)
        self.recent_tree.column("source", width=150, minwidth=110, stretch=False)
        self.recent_tree.column("message", width=540, minwidth=220, stretch=True)
        self.recent_tree.grid(row=0, column=0, sticky="nsew")

        vscroll = ttk.Scrollbar(
            activity_frame, orient="vertical", command=self.recent_tree.yview
        )
        vscroll.grid(row=0, column=1, sticky="ns")
        self.recent_tree.configure(yscrollcommand=vscroll.set)

    def refresh_dashboard(self) -> None:
        """Pull latest status values and recent activity logs onto the dashboard."""
        snapshot = self.status_provider()
        for key, var in self.kpi_vars.items():
            if key in snapshot:
                var.set(snapshot[key])

        for iid in self.recent_tree.get_children():
            self.recent_tree.delete(iid)
        for ts, src, msg in self.recent_logs_provider()[:15]:
            self.recent_tree.insert("", tk.END, values=(ts, src, msg))
