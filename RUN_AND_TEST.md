# NMMS Autopilot — How to Run, Test, and Update

> **Maintenance Rule:** Update this file whenever changes are made to the `nmms-autopilot` folder (such as new routes, CLI flags, `settings.yaml` keys, tools, or test suites).

---

## 1. First-Time Setup

```powershell
cd c:\Users\OMEN\Desktop\NMMS\nmms-autopilot

# Create and activate virtual environment (Windows PowerShell)
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# macOS / Linux equivalent:
# python3 -m venv .venv && source .venv/bin/activate

# Install Python dependencies and Chromium browser
pip install -r requirements.txt
playwright install chromium

# Initialize the main SQLite database (data/autopilot.db)
python -m app.db init
```

---

## 2. Start Both Servers

Open two separate terminals inside `nmms-autopilot` with the virtual environment activated:

**Terminal 1 — Mock KSEAB Portal (Port 5001):**
```powershell
.\.venv\Scripts\python.exe run_portal.py
```

**Terminal 2 — Main App & Headmaster Dashboard (Port 5000):**
```powershell
.\.venv\Scripts\python.exe run_app.py
```

Open in your browser:
- Headmaster Dashboard & Pipeline Panel: `http://127.0.0.1:5000/dashboard`
- Needs Review & Not Eligible List: `http://127.0.0.1:5000/needs-review`
- CSV Import Errors: `http://127.0.0.1:5000/import-errors`
- Past & Current Bot Runs: `http://127.0.0.1:5000/runs`
- Mock Portal Home: `http://127.0.0.1:5001/`

---

## 3. Seed Demo Data & Reset the Mock Portal

Before running the bot standalone (while teammate modules in `modules/` are still stubs):

```powershell
# Insert 5 sample students as READY and create valid synthetic JPEGs in data/processed/
.\.venv\Scripts\python.exe -m tools.seed_demo

# Clear portal/portal.db before a fresh run (or visit http://localhost:5001/portal/reset)
.\.venv\Scripts\python.exe -c "import urllib.request; print(urllib.request.urlopen('http://localhost:5001/portal/reset').status)"
```

Demo login credentials for the Mock Portal (configured in `settings.yaml`, never typed by the bot):
- **U-DISE Code:** `29123456789`
- **Password:** `29123456789@123`
- **OTP:** `123456`

---

## 4. Run the Bot (`bot/bot.py`)

You can start the bot from the **Pipeline Panel** on `http://127.0.0.1:5000/dashboard` or directly from the terminal:

```powershell
# 1. Interactive Page Mode (default): fills & highlights each page, shows banner, waits for you to click VIEW / Submit
.\.venv\Scripts\python.exe -m bot.bot --mode page

# 2. Automatic Mode: fills and clicks VIEW / Submit automatically at visible pace (400 ms slow-mo)
.\.venv\Scripts\python.exe -m bot.bot --mode auto

# Optional flags:
#   --dry-run    Fill forms without clicking final Submit
#   --limit N    Process at most N READY students
#   --fast       Turn off slow_mo and highlight pauses
#   --headless   Run Chromium headless (only when testing without manual login)
```

At the end of a headed run, an overlay shows the totals in the browser window; press **Enter** in the terminal to close the browser.

After a run, measure accuracy and average seconds per student:
```powershell
.\.venv\Scripts\python.exe -m tools.measure_bot
```

---

## 5. Run All Automated Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Current test suites:
- `tests/test_foundation.py` — DB helpers, `refresh_ready`, mock portal login/SATS fetch/upload validation/duplicate rejection, main app health, and module stubs.
- `tests/test_bot.py` — Non-localhost URL refusal, `auto` mode (4 submitted, `108000004` marked `NEEDS_REVIEW`, rerun skips submitted), `dry_run`, and `page` mode waiting + `HEADMASTER_EDITED` logging.
- `tests/test_dashboard.py` — `/api/summary` JSON counts, dashboard/detail/runs/errors routes, and pipeline `"This step is not built yet"` responses for stubs.

---

## Change Log

- **2026-12-11:** Added `RUN_AND_TEST.md` alongside `page`/`auto` bot modes, visible pacing/highlighting, end-of-run browser overlay, live `run_log` tracking, `/dashboard` UI (`app/dashboard.py`, `app/pipeline.py`), and `tests/test_dashboard.py`.
