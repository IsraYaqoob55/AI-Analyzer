# Web Scraping & AI Automation Studio

A modular Python desktop application built with **Tkinter**, **ttk**, **Requests**, **BeautifulSoup**, **Playwright**, **Pandas**, **Matplotlib**, **Schedule**, and **Groq AI**. Designed for classroom demonstrations and hands-on learning of web scraping, browser automation, change monitoring, task scheduling, data visualization, and AI-assisted data analysis.

---

## Features

1. **Home Dashboard** — Live status overview across all modules, quick-launch cards, and a recent activity feed.
2. **Web Scraper & Export** — Fetch webpage HTML previews, extract structured quotes (`Quote`, `Author`, `Tags`) with BeautifulSoup, automatically paginate with `requests.Session()` and thread-safe cancellation (`Stop Scraping`), and export collected records to **CSV**, **Excel (`.xlsx`)**, or **JSON** via Pandas & `openpyxl`.
3. **HTML Inspector** — Inspect live webpages using BeautifulSoup `select()` CSS selectors (`h1`, `.quote`, `.author`, etc.) with clickable guidance examples and side-by-side **Extracted Text** and **Matching HTML** panes.
4. **Browser Automation** — Control Playwright Chromium from a dedicated background worker thread: launch/close Chromium, open URLs, extract page titles, capture full-page screenshots into `assets/screenshots/`, and run automated form submission on `https://www.selenium.dev/selenium/web/web-form.html`.
5. **Website Monitor** — Periodically check a target URL + CSS selector against stored baselines in `output/monitor_history.json` (`BASELINE RECORDED`, `NO CHANGES`, `NEW CHANGE DETECTED`), respecting `robots.txt` and rate limits. Includes `assets/sample_page.html` for local testing.
6. **Task Scheduler** — Schedule recurring scraping jobs in minutes using `schedule` with Python `logging` to `output/logs/scheduler.log` and exception resilience.
7. **AI Analysis (Groq)** — Load `GROQ_API_KEY` safely from `.env` via `python-dotenv`, select configurable Groq models, batch/limit large datasets, generate summaries/topics/categories, and ask custom questions via **Ask AI**.
8. **Data Analytics** — Pandas metrics (**Total Scraped Records**, **Unique Authors**, **Most Common Tags**) and embedded Matplotlib bar charts (**Top 10 Tags**, **Records by Author**) via `FigureCanvasTkAgg`, automatically refreshed after scraping.
9. **Activity Logs & Settings** — Real-time status bar, centralized activity log (`output/logs/app_activity.log`), and persistent settings (`output/app_settings.json`).

---

## Project Structure

```text
p15/
├── main.py                  # Application shell, sidebar navigation, Web Scraper & Export
├── dashboard.py             # Home Dashboard view
├── html_inspector.py        # CSS selector HTML Inspector module
├── browser_automation.py    # Playwright Chromium & Form Automation module
├── monitor.py               # Website Change Monitoring module
├── scheduler.py             # Task Scheduler module with file logging
├── ai_analyzer.py           # Groq AI analysis & Q&A module
├── analytics.py             # Pandas & Matplotlib Data Analytics dashboard
├── settings_manager.py      # Application Settings & centralized Activity Logs
├── requirements.txt         # External Python dependencies
├── .gitignore               # Excludes .env, .venv, __pycache__, output/, screenshots
├── README.md                # Documentation
├── assets/
│   ├── app_icon.png         # Desktop application icon (PNG)
│   ├── app_icon.ico         # Desktop application icon (ICO)
│   ├── sample_page.html     # Local sample page for change-monitoring demos
│   └── screenshots/         # Saved Playwright screenshots (created automatically)
└── output/                  # Exported CSV/XLSX/JSON files, settings, history, and logs/
```

---

## Setup & Installation

### 1. Activate the Virtual Environment

**Windows (PowerShell):**
```powershell
.\.venv\Scripts\Activate.ps1
```

### 2. Install Python Dependencies

```powershell
pip install -r requirements.txt
```

*(Tkinter is included with standard Python installations and is not installed via `pip`.)*

### 3. Install Playwright Chromium Binary

```powershell
python -m playwright install chromium
```

### 4. Configure Groq API Key (Optional for AI Analysis)

Create or keep your `.env` file in the project root with:
```env
GROQ_API_KEY=your_groq_api_key_here
```

Never commit `.env` to version control (`.gitignore` excludes it automatically).

---

## Running the Application

With `.venv` activated (or via `.\.venv\Scripts\python.exe main.py`):

```powershell
python main.py
```

In **Antigravity IDE**:
1. Open the project folder (`p15`).
2. Select the `.venv` Python interpreter (`Ctrl+Shift+P` → **Python: Select Interpreter**).
3. Run `main.py` via the Run (`▶`) button or integrated terminal (`python main.py`).

---

## Responsible Scraping & Classroom Notes

- Only scrape websites you have permission to access and respect `robots.txt` and rate limits.
- Built-in practice targets used in demonstrations:
  - `https://quotes.toscrape.com/` (scraping, pagination, selector inspection)
  - `https://www.selenium.dev/selenium/web/web-form.html` (form automation with dummy test inputs only)
  - `assets/sample_page.html` (local change-monitoring demo)
