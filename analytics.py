"""Data Analytics module - Pandas metrics and embedded Matplotlib charts."""

from collections.abc import Callable
import tkinter as tk
from tkinter import ttk

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator
import pandas as pd

RecordsProvider = Callable[[], list[dict[str, object]]]


def _extract_tag_series(df: pd.DataFrame) -> pd.Series:
    """Flatten list or comma-separated tags from a DataFrame into a clean Series."""
    if "tags" not in df.columns or df.empty:
        return pd.Series(dtype="object")

    def normalize_tags(value: object) -> list[str]:
        if isinstance(value, (list, tuple)):
            return [str(t).strip() for t in value if str(t).strip()]
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return []

    exploded = df["tags"].apply(normalize_tags).explode().dropna()
    return exploded[exploded.astype(str).str.len() > 0]


def compute_analytics(records: list[dict[str, object]]) -> dict[str, object]:
    """Compute summary statistics and top tag/author counts using Pandas."""
    if not records:
        return {
            "total_records": 0,
            "unique_authors": 0,
            "top_tags": pd.Series(dtype="int64"),
            "author_counts": pd.Series(dtype="int64"),
            "most_common_tags_label": "—",
        }

    df = pd.DataFrame(records)
    total_records = int(len(df))

    if "author" in df.columns:
        authors = (
            df["author"]
            .fillna("(Unknown)")
            .astype(str)
            .str.strip()
            .replace("", "(Unknown)")
        )
        unique_authors = int(authors.nunique())
        author_counts = authors.value_counts().head(10)
    else:
        unique_authors = 0
        author_counts = pd.Series(dtype="int64")

    tag_series = _extract_tag_series(df)
    tag_counts = tag_series.value_counts() if not tag_series.empty else pd.Series(dtype="int64")
    top_tags = tag_counts.head(10)

    if top_tags.empty:
        most_common_label = "No tags found"
    else:
        top_items = [f"{name} ({int(cnt)})" for name, cnt in top_tags.head(3).items()]
        most_common_label = ", ".join(top_items)

    return {
        "total_records": total_records,
        "unique_authors": unique_authors,
        "top_tags": top_tags,
        "author_counts": author_counts,
        "most_common_tags_label": most_common_label,
    }


class DataAnalyticsTab(ttk.Frame):
    """Dedicated Tkinter dashboard tab with Pandas metrics and Matplotlib charts."""

    def __init__(
        self,
        parent: tk.Misc,
        records_provider: RecordsProvider | None = None,
    ) -> None:
        super().__init__(parent, padding=16)

        self.records_provider = records_provider or (lambda: [])

        self.total_records_var = tk.StringVar(value="0")
        self.unique_authors_var = tk.StringVar(value="0")
        self.most_common_tags_var = tk.StringVar(value="—")
        self.status_var = tk.StringVar(
            value="Ready. Scrape quotes or click Refresh Analytics to update charts."
        )

        self._build_ui()
        self.refresh_analytics()

    def _build_ui(self) -> None:
        """Build the KPI cards and embedded Matplotlib FigureCanvasTkAgg area."""
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        # Header row with Refresh button
        header_frame = ttk.Frame(self)
        header_frame.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        header_frame.columnconfigure(0, weight=1)

        ttk.Label(
            header_frame,
            text="Data Analytics Dashboard",
            style="Header.TLabel",
        ).grid(row=0, column=0, sticky="w")
        ttk.Label(
            header_frame,
            text="Live Pandas statistics and Matplotlib charts built from scraped records.",
            style="Subheader.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))

        self.refresh_button = ttk.Button(
            header_frame,
            text="Refresh Analytics",
            command=self.refresh_analytics,
        )
        self.refresh_button.grid(row=0, column=1, rowspan=2, sticky="e")

        # KPI Summary Cards
        kpi_frame = ttk.Frame(self)
        kpi_frame.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        for col in range(3):
            kpi_frame.columnconfigure(col, weight=1)

        self._create_kpi_card(
            kpi_frame,
            column=0,
            title="Total Scraped Records",
            variable=self.total_records_var,
            padx=(0, 8),
        )
        self._create_kpi_card(
            kpi_frame,
            column=1,
            title="Unique Authors",
            variable=self.unique_authors_var,
            padx=(4, 4),
        )
        self._create_kpi_card(
            kpi_frame,
            column=2,
            title="Most Common Tags",
            variable=self.most_common_tags_var,
            padx=(8, 0),
            small_value=True,
        )

        # Matplotlib Charts Panel
        charts_frame = ttk.LabelFrame(
            self,
            text="Visual Analytics (Top 10 Tags & Records by Author)",
            padding=10,
        )
        charts_frame.grid(row=2, column=0, sticky="nsew", pady=(0, 8))
        charts_frame.columnconfigure(0, weight=1)
        charts_frame.rowconfigure(0, weight=1)

        self.figure = Figure(figsize=(9.5, 4.4), dpi=100, facecolor="#ffffff")
        self.canvas = FigureCanvasTkAgg(self.figure, master=charts_frame)
        self.canvas.get_tk_widget().grid(row=0, column=0, sticky="nsew")

        # Bottom status label
        ttk.Label(
            self,
            textvariable=self.status_var,
            style="StatusBar.TLabel",
        ).grid(row=3, column=0, sticky="w")

    def _create_kpi_card(
        self,
        parent: ttk.Frame,
        column: int,
        title: str,
        variable: tk.StringVar,
        padx: tuple[int, int],
        small_value: bool = False,
    ) -> None:
        """Create a styled KPI summary card inside the dashboard header row."""
        card = ttk.LabelFrame(parent, text=title, padding=12)
        card.grid(row=0, column=column, sticky="nsew", padx=padx)
        card.columnconfigure(0, weight=1)

        font_spec = ("Segoe UI", 11, "bold") if small_value else ("Segoe UI", 18, "bold")
        ttk.Label(
            card,
            textvariable=variable,
            font=font_spec,
            foreground="#1F4E79",
            wraplength=280,
        ).grid(row=0, column=0, sticky="w")

    def refresh_analytics(self) -> dict[str, object]:
        """Recompute Pandas statistics from current records and redraw charts."""
        records = list(self.records_provider())
        stats = compute_analytics(records)

        total_records = int(stats["total_records"])  # type: ignore[arg-type]
        unique_authors = int(stats["unique_authors"])  # type: ignore[arg-type]
        top_tags: pd.Series = stats["top_tags"]  # type: ignore[assignment]
        author_counts: pd.Series = stats["author_counts"]  # type: ignore[assignment]

        self.total_records_var.set(str(total_records))
        self.unique_authors_var.set(str(unique_authors))
        self.most_common_tags_var.set(str(stats["most_common_tags_label"]))

        self._draw_charts(top_tags, author_counts)

        if total_records == 0:
            self.status_var.set("No scraped records yet. Scrape quotes to populate charts.")
        else:
            self.status_var.set(
                f"Analytics updated for {total_records} record(s) and {unique_authors} author(s)."
            )
        return stats

    def _draw_charts(self, top_tags: pd.Series, author_counts: pd.Series) -> None:
        """Render Top 10 Tags and Records by Author charts on the embedded figure."""
        self.figure.clear()
        ax_tags = self.figure.add_subplot(1, 2, 1)
        ax_authors = self.figure.add_subplot(1, 2, 2)

        self._render_tags_chart(ax_tags, top_tags)
        self._render_authors_chart(ax_authors, author_counts)

        self.figure.tight_layout(pad=2.2)
        self.canvas.draw_idle()

    def _render_tags_chart(self, ax: object, top_tags: pd.Series) -> None:
        """Draw vertical bar chart of the top 10 tags (or empty-state message)."""
        ax.set_title("Top 10 Tags", fontsize=11, fontweight="bold", pad=10)
        if top_tags.empty:
            self._render_empty_axis(ax, "No tag data available.\nScrape quotes to view top tags.")
            return

        labels = [str(label) for label in top_tags.index]
        values = [int(val) for val in top_tags.values]
        bars = ax.bar(labels, values, color="#2563EB", edgecolor="#1E40AF", linewidth=0.6)
        ax.set_ylabel("Count", fontsize=9)
        ax.yaxis.set_major_locator(MaxNLocator(integer=True))
        ax.tick_params(axis="x", labelrotation=35, labelsize=8)
        ax.grid(axis="y", linestyle="--", alpha=0.35)
        ax.set_axisbelow(True)
        for bar in bars:
            height = bar.get_height()
            ax.annotate(
                f"{int(height)}",
                xy=(bar.get_x() + bar.get_width() / 2, height),
                xytext=(0, 3),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=8,
            )

    def _render_authors_chart(self, ax: object, author_counts: pd.Series) -> None:
        """Draw horizontal bar chart of records by author (or empty-state message)."""
        ax.set_title("Records by Author (Top 10)", fontsize=11, fontweight="bold", pad=10)
        if author_counts.empty:
            self._render_empty_axis(
                ax, "No author data available.\nScrape quotes to view author counts."
            )
            return

        labels = [str(label) for label in author_counts.index]
        values = [int(val) for val in author_counts.values]
        bars = ax.barh(labels, values, color="#0D9488", edgecolor="#115E59", linewidth=0.6)
        ax.invert_yaxis()
        ax.set_xlabel("Records", fontsize=9)
        ax.xaxis.set_major_locator(MaxNLocator(integer=True))
        ax.tick_params(axis="y", labelsize=8)
        ax.grid(axis="x", linestyle="--", alpha=0.35)
        ax.set_axisbelow(True)
        for bar in bars:
            width = bar.get_width()
            ax.annotate(
                f"{int(width)}",
                xy=(width, bar.get_y() + bar.get_height() / 2),
                xytext=(4, 0),
                textcoords="offset points",
                ha="left",
                va="center",
                fontsize=8,
            )

    def _render_empty_axis(self, ax: object, message: str) -> None:
        """Display a clean empty-dataset placeholder inside a chart axis."""
        ax.text(
            0.5,
            0.5,
            message,
            ha="center",
            va="center",
            fontsize=10,
            color="#64748B",
            transform=ax.transAxes,
        )
        ax.set_xticks([])
        ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set_color("#CBD5E1")
