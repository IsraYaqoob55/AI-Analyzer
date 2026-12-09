"""AI Analysis module - Analyze scraped records using the Groq Python SDK."""

from collections.abc import Callable
import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from dotenv import load_dotenv
from groq import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    Groq,
    RateLimitError,
)

ENV_PATH = Path(__file__).resolve().parent / ".env"
DEFAULT_GROQ_MODEL = "llama-3.3-70b-versatile"
GROQ_MODELS: list[str] = [
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "qwen/qwen3-32b",
]

MAX_RECORDS_TOTAL = 100
BATCH_SIZE = 25
ASK_AI_MAX_RECORDS = 40
MAX_QUOTE_CHARS = 280
QUEUE_POLL_INTERVAL_MS = 100

RecordsProvider = Callable[[], list[dict[str, object]]]


def load_groq_api_key(env_path: Path = ENV_PATH) -> str:
    """Load GROQ_API_KEY from .env without modifying .env or revealing the key."""
    if env_path.exists():
        load_dotenv(dotenv_path=env_path, override=False)
    else:
        load_dotenv(override=False)
    return (os.getenv("GROQ_API_KEY") or "").strip()


def format_groq_error(exc: Exception, api_key: str = "") -> str:
    """Convert Groq SDK and network exceptions into safe, clear GUI messages."""
    if isinstance(exc, AuthenticationError):
        return (
            "Groq API authentication failed. Please check that GROQ_API_KEY in your .env file is valid."
        )
    if isinstance(exc, RateLimitError):
        return (
            "Groq API rate limit reached. Please wait a moment and try again, or analyze fewer records."
        )
    if isinstance(exc, APITimeoutError):
        return "The Groq API request timed out. Please check your connection and try again."
    if isinstance(exc, APIConnectionError):
        return "Could not connect to the Groq API. Please check your internet connection."

    raw_msg = str(exc)
    if api_key:
        raw_msg = raw_msg.replace(api_key, "***")
    if isinstance(exc, APIStatusError):
        return f"Groq API error (HTTP {exc.status_code}): {raw_msg}"
    return f"AI analysis error: {raw_msg}"


def format_record_compact(index: int, record: dict[str, object]) -> str:
    """Format a single scraped record compactly to minimize token usage."""
    quote_text = str(record.get("quote", "")).strip()
    if len(quote_text) > MAX_QUOTE_CHARS:
        quote_text = f"{quote_text[:MAX_QUOTE_CHARS - 3]}..."
    author = str(record.get("author", "(Unknown)")).strip()
    raw_tags = record.get("tags", [])
    if isinstance(raw_tags, (list, tuple)):
        tags_text = ", ".join(str(t) for t in raw_tags)
    else:
        tags_text = str(raw_tags)
    tag_suffix = f" [tags: {tags_text}]" if tags_text else ""
    return f"{index}. {quote_text} — {author}{tag_suffix}"


def prepare_batches(
    records: list[dict[str, object]],
    max_records: int = MAX_RECORDS_TOTAL,
    batch_size: int = BATCH_SIZE,
) -> tuple[list[list[str]], int, bool]:
    """Limit and split records into compact text batches to avoid excessive token usage."""
    capped = records[:max_records]
    was_truncated = len(records) > max_records
    formatted = [
        format_record_compact(idx, rec) for idx, rec in enumerate(capped, start=1)
    ]
    batches = [
        formatted[i : i + batch_size] for i in range(0, len(formatted), batch_size)
    ]
    return batches, len(capped), was_truncated


def _call_groq_chat(
    client: Groq,
    model: str,
    system_prompt: str,
    user_prompt: str,
    max_tokens: int = 900,
) -> str:
    """Execute a single Groq chat completion request and return trimmed text."""
    completion = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.3,
        max_tokens=max_tokens,
    )
    content = completion.choices[0].message.content if completion.choices else ""
    return (content or "").strip() or "(Empty response from Groq)"


def analyze_records_with_groq(
    client: Groq,
    model: str,
    records: list[dict[str, object]],
    progress_callback: Callable[[str], None] | None = None,
) -> str:
    """Summarize, extract topics/keywords, and categorize scraped records via Groq."""
    batches, analyzed_count, was_truncated = prepare_batches(records)
    if not batches:
        raise ValueError("No scraped records available to analyze.")

    system_prompt = (
        "You are a concise data analyst helping inspect scraped web data. "
        "Provide clear, structured markdown-free plain text with clear headings."
    )

    if len(batches) == 1:
        if progress_callback:
            progress_callback(
                f"Analyzing {analyzed_count} record(s) with {model}..."
            )
        joined = "\n".join(batches[0])
        prompt = (
            f"Analyze these {analyzed_count} scraped records:\n\n"
            f"{joined}\n\n"
            "Provide:\n"
            "1. Summary: concise overview of the dataset.\n"
            "2. Common Topics & Keywords: recurring themes, authors, and top keywords.\n"
            "3. Categories: group the records into clear thematic categories with brief examples."
        )
        result = _call_groq_chat(client, model, system_prompt, prompt)
    else:
        batch_digests: list[str] = []
        total_batches = len(batches)
        for idx, batch in enumerate(batches, start=1):
            if progress_callback:
                progress_callback(
                    f"Analyzing batch {idx}/{total_batches} ({len(batch)} records)..."
                )
            batch_prompt = (
                f"Batch {idx} of {total_batches} ({len(batch)} records):\n\n"
                + "\n".join(batch)
                + "\n\nExtract a brief batch summary, main topics/keywords, and provisional categories."
            )
            digest = _call_groq_chat(
                client, model, system_prompt, batch_prompt, max_tokens=450
            )
            batch_digests.append(f"--- Batch {idx} ---\n{digest}")

        if progress_callback:
            progress_callback("Combining batch analyses into final report...")
        synthesis_prompt = (
            f"Combine these {total_batches} batch analyses covering {analyzed_count} scraped records:\n\n"
            + "\n\n".join(batch_digests)
            + "\n\nProduce one unified report with:\n"
            "1. Summary\n"
            "2. Common Topics & Keywords\n"
            "3. Categorized Breakdown"
        )
        result = _call_groq_chat(client, model, system_prompt, synthesis_prompt)

    if was_truncated:
        note = (
            f"[Note: Dataset limited to first {analyzed_count} of {len(records)} "
            f"records in batches of {BATCH_SIZE} to control token usage.]\n\n"
        )
        return note + result
    return result


def ask_ai_about_records(
    client: Groq,
    model: str,
    records: list[dict[str, object]],
    question: str,
) -> str:
    """Answer a user question grounded in a token-limited sample of scraped records."""
    batches, included_count, was_truncated = prepare_batches(
        records, max_records=ASK_AI_MAX_RECORDS, batch_size=ASK_AI_MAX_RECORDS
    )
    context_lines = "\n".join(batches[0]) if batches else ""
    truncation_note = (
        f" (showing first {included_count} of {len(records)} records)"
        if was_truncated
        else ""
    )

    system_prompt = (
        "You answer user questions based strictly on the provided scraped records. "
        "Be concise, accurate, and mention if something is not present in the sample."
    )
    user_prompt = (
        f"Scraped Records{truncation_note}:\n{context_lines}\n\n"
        f"User Question: {question}"
    )
    return _call_groq_chat(client, model, system_prompt, user_prompt, max_tokens=700)


class AIAnalysisTab(ttk.Frame):
    """Dedicated Tkinter tab for analyzing scraped data and asking Groq AI."""

    def __init__(
        self,
        parent: tk.Misc,
        records_provider: RecordsProvider | None = None,
        env_path: Path = ENV_PATH,
    ) -> None:
        super().__init__(parent, padding=16)

        self.records_provider = records_provider or (lambda: [])
        self.env_path = env_path
        self.result_queue: queue.Queue[tuple[int, str, object]] = queue.Queue()
        self.active_request_id = 0
        self.is_busy = False

        self.model_var = tk.StringVar(value=DEFAULT_GROQ_MODEL)
        self.question_var = tk.StringVar(value="")
        self.records_info_var = tk.StringVar(value="Available Records: 0")
        self.activity_var = tk.StringVar(
            value="Ready. Scrape quotes first, then click Analyze Scraped Data or Ask AI."
        )

        self._build_ui()
        self.refresh_record_count()
        self.after(QUEUE_POLL_INTERVAL_MS, self._poll_queue)

    def _build_ui(self) -> None:
        """Build the AI Analysis configuration, prompt, and scrollable output panes."""
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        # Header
        header_frame = ttk.Frame(self)
        header_frame.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(
            header_frame,
            text="AI Analysis (Groq)",
            style="Header.TLabel",
        ).grid(row=0, column=0, sticky="w")
        ttk.Label(
            header_frame,
            text="Generate summaries, topics, keywords, and categories or ask questions about scraped data.",
            style="Subheader.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))

        # Controls section
        controls_frame = ttk.LabelFrame(
            self, text="Groq Configuration & Prompts", padding=12
        )
        controls_frame.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        controls_frame.columnconfigure(1, weight=1)

        ttk.Label(controls_frame, text="Groq Model:", style="FieldLabel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        self.model_combo = ttk.Combobox(
            controls_frame,
            textvariable=self.model_var,
            values=GROQ_MODELS,
            font=("Consolas", 10),
        )
        self.model_combo.grid(row=0, column=1, sticky="ew", padx=(0, 12), pady=(0, 8))

        ttk.Label(
            controls_frame,
            textvariable=self.records_info_var,
            style="Counter.TLabel",
        ).grid(row=0, column=2, sticky="e", padx=(0, 10), pady=(0, 8))

        self.refresh_button = ttk.Button(
            controls_frame, text="Refresh Count", command=self.refresh_record_count
        )
        self.refresh_button.grid(row=0, column=3, padx=(0, 6), pady=(0, 8))

        self.analyze_button = ttk.Button(
            controls_frame,
            text="Analyze Scraped Data",
            command=self.start_analyze_data,
        )
        self.analyze_button.grid(row=0, column=4, pady=(0, 8))

        ttk.Label(controls_frame, text="Ask AI:", style="FieldLabel.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 8)
        )
        self.question_entry = ttk.Entry(
            controls_frame, textvariable=self.question_var, font=("Segoe UI", 10)
        )
        self.question_entry.grid(
            row=1, column=1, columnspan=2, sticky="ew", padx=(0, 10)
        )
        self.question_entry.bind("<Return>", lambda _event: self.start_ask_ai())

        self.ask_button = ttk.Button(
            controls_frame, text="Ask AI", command=self.start_ask_ai
        )
        self.ask_button.grid(row=1, column=3, padx=(0, 6))

        self.clear_button = ttk.Button(
            controls_frame, text="Clear", command=self.clear_output
        )
        self.clear_button.grid(row=1, column=4)

        # Response section
        response_frame = ttk.LabelFrame(self, text="Groq AI Response", padding=10)
        response_frame.grid(row=2, column=0, sticky="nsew", pady=(0, 10))
        response_frame.columnconfigure(0, weight=1)
        response_frame.rowconfigure(0, weight=1)

        self.response_text = tk.Text(
            response_frame,
            wrap="word",
            font=("Segoe UI", 10),
            state="disabled",
            relief="solid",
            borderwidth=1,
            padx=10,
            pady=10,
        )
        self.response_text.grid(row=0, column=0, sticky="nsew")

        vscroll = ttk.Scrollbar(
            response_frame, orient="vertical", command=self.response_text.yview
        )
        vscroll.grid(row=0, column=1, sticky="ns")
        self.response_text.configure(yscrollcommand=vscroll.set)

        # Bottom status bar with loading indicator
        status_frame = ttk.Frame(self)
        status_frame.grid(row=3, column=0, sticky="ew")
        status_frame.columnconfigure(0, weight=1)

        ttk.Label(
            status_frame, textvariable=self.activity_var, style="StatusBar.TLabel"
        ).grid(row=0, column=0, sticky="w")

        self.progress = ttk.Progressbar(status_frame, mode="indeterminate", length=180)
        self.progress.grid(row=0, column=1, sticky="e", padx=(12, 0))

    def refresh_record_count(self) -> int:
        """Read current scraped record count from the scraping module."""
        count = len(self.records_provider())
        self.records_info_var.set(f"Available Records: {count}")
        return count

    def start_analyze_data(self) -> None:
        """Validate data and API key, then analyze scraped records on a worker thread."""
        self._start_ai_task("analyze")

    def start_ask_ai(self) -> None:
        """Validate question, data, and API key, then query Groq on a worker thread."""
        self._start_ai_task("ask")

    def _start_ai_task(self, mode: str) -> None:
        """Validate inputs and launch background Groq API work."""
        if self.is_busy:
            return

        records = list(self.records_provider())
        self.records_info_var.set(f"Available Records: {len(records)}")
        if not records:
            messagebox.showwarning(
                "No Scraped Data",
                "No collected records are available yet.\n"
                "Go to the Web Scraper tab and run Scrape Quotes or Scrape All Pages first.",
            )
            return

        model = self.model_var.get().strip()
        if not model:
            messagebox.showwarning(
                "Missing Model",
                "Please select or enter a Groq model name.",
            )
            self.model_combo.focus_set()
            return

        question = self.question_var.get().strip()
        if mode == "ask" and not question:
            messagebox.showwarning(
                "Missing Question",
                "Please enter a question in the Ask AI field.",
            )
            self.question_entry.focus_set()
            return

        api_key = load_groq_api_key(self.env_path)
        if not api_key:
            messagebox.showwarning(
                "Missing API Key",
                "GROQ_API_KEY was not found.\n"
                "Please add GROQ_API_KEY=... to your .env file without sharing it.",
            )
            return

        self.active_request_id += 1
        request_id = self.active_request_id
        busy_msg = (
            f"Analyzing {min(len(records), MAX_RECORDS_TOTAL)} record(s) using {model}..."
            if mode == "analyze"
            else f"Asking {model}..."
        )
        self._set_loading_state(True, busy_msg)

        worker = threading.Thread(
            target=self._ai_worker,
            args=(request_id, mode, api_key, model, records, question),
            daemon=True,
            name="GroqAIWorker",
        )
        worker.start()

    def _ai_worker(
        self,
        request_id: int,
        mode: str,
        api_key: str,
        model: str,
        records: list[dict[str, object]],
        question: str,
    ) -> None:
        """Execute Groq SDK calls in a background thread."""
        try:
            client = Groq(api_key=api_key)
            if mode == "analyze":
                response_text = analyze_records_with_groq(
                    client,
                    model,
                    records,
                    progress_callback=lambda msg: self.result_queue.put(
                        (request_id, "progress", msg)
                    ),
                )
            else:
                response_text = ask_ai_about_records(client, model, records, question)
            self.result_queue.put((request_id, "success", response_text))
        except Exception as exc:
            safe_error = format_groq_error(exc, api_key=api_key)
            self.result_queue.put((request_id, "error", safe_error))

    def _poll_queue(self) -> None:
        """Process Groq results safely on the Tkinter main thread via after()."""
        try:
            while True:
                request_id, kind, payload = self.result_queue.get_nowait()
                if request_id != self.active_request_id:
                    continue

                if kind == "progress":
                    self.activity_var.set(str(payload))
                    continue

                self._set_loading_state(False)
                if kind == "success":
                    self._set_response_text(str(payload))
                    self.activity_var.set("Groq AI response received.")
                elif kind == "error":
                    self.activity_var.set("Groq AI request failed.")
                    messagebox.showerror("Groq AI Error", str(payload))
        except queue.Empty:
            pass
        finally:
            self.after(QUEUE_POLL_INTERVAL_MS, self._poll_queue)

    def clear_output(self) -> None:
        """Clear the AI question input and response text area."""
        self.active_request_id += 1
        self._set_loading_state(False)
        self.question_var.set("")
        self._set_response_text("")
        self.refresh_record_count()
        self.activity_var.set("Cleared AI output.")

    def _set_loading_state(self, loading: bool, message: str | None = None) -> None:
        """Toggle busy indicators while waiting for Groq API responses."""
        self.is_busy = loading
        state = "disabled" if loading else "normal"
        self.analyze_button.configure(state=state)
        self.ask_button.configure(state=state)
        self.refresh_button.configure(state=state)
        self.model_combo.configure(state=state)
        if loading:
            self.progress.start(12)
        else:
            self.progress.stop()
        if message is not None:
            self.activity_var.set(message)

    def _set_response_text(self, content: str) -> None:
        """Replace the contents of the read-only scrollable response text area."""
        self.response_text.configure(state="normal")
        self.response_text.delete("1.0", tk.END)
        if content:
            self.response_text.insert("1.0", content)
        self.response_text.configure(state="disabled")
