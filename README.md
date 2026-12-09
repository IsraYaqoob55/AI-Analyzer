# AI Analyzer — Web Scraping & AI Automation Studio

![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![GUI](https://img.shields.io/badge/GUI-Tkinter-informational)

A modular Python desktop application for web scraping, browser automation, change monitoring, task scheduling, data analytics and AI-assisted analysis powered by Groq. Built with Tkinter, Requests, BeautifulSoup, Playwright, Pandas, Matplotlib and Schedule.

## Features

| Module | Description |
|---|---|
| **Home Dashboard** | Live status across all modules, quick-launch cards, recent activity feed. |
| **Web Scraper & Export** | Scrape quotes (text, author, tags) with BeautifulSoup, automatic pagination, cancellable runs, export to CSV, Excel or JSON. |
| **HTML Inspector** | Test CSS selectors against live pages with side-by-side extracted text and matching HTML. |
| **Browser Automation** | Playwright Chromium on a background worker: open URLs, read titles, full-page screenshots, automated form filling. |
| **Website Monitor** | Track a URL and CSS selector against stored baselines; respects `robots.txt` and rate limits. |
| **Task Scheduler** | Recurring scraping jobs with file logging and exception resilience. |
| **AI Analysis (Groq)** | Summaries, topics and categories for scraped data, plus free-form questions via *Ask AI*. |
| **Data Analytics** | Pandas metrics and embedded Matplotlib charts (top tags, records by author). |
| **Logs & Settings** | Central activity log and persistent settings. |

## Quick Start

```bash
git clone https://github.com/IsraYaqoob55/AI-Analyzer.git
cd AI-Analyzer

python -m venv .venv
# Windows: .\.venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate

pip install -r requirements.txt
python -m playwright install chromium

cp .env.example .env      # then add your GROQ_API_KEY (optional, for AI features)
python main.py
```

Tkinter ships with standard Python installs (on some Linux distros: `sudo apt install python3-tk`).

## Configuration

| Variable | Required | Purpose |
|---|---|---|
| `GROQ_API_KEY` | Only for AI Analysis | Groq API key, loaded from `.env`. Never commit this file. |

Runtime data (exports, settings, monitor history, logs) is written to `output/`, which is git-ignored.

## Project Structure

```text
.
├── main.py                 # App shell, navigation, Web Scraper & Export
├── dashboard.py            # Home dashboard
├── html_inspector.py       # CSS selector inspector
├── browser_automation.py   # Playwright automation
├── monitor.py              # Website change monitor
├── scheduler.py            # Task scheduler
├── ai_analyzer.py          # Groq AI analysis
├── analytics.py            # Pandas / Matplotlib analytics
├── settings_manager.py     # Settings and activity logs
├── requirements.txt
├── .env.example
├── LICENSE
└── assets/                 # Icons and sample page for monitor demos
```

## Responsible Use

Only scrape sites you have permission to access, and respect `robots.txt` and rate limits. Practice targets used by the app:

- https://quotes.toscrape.com/ (scraping, pagination, selectors)
- https://www.selenium.dev/selenium/web/web-form.html (form automation, dummy data only)
- `assets/sample_page.html` (local monitoring demo)

## License

Released under the [MIT License](LICENSE).
