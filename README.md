# NMMS Autopilot (Prototype Demo)

Third-semester B.Tech community project prototype to help headmasters in Karnataka prepare and submit Class 8 NMMS scholarship applications on a **local Mock KSEAB Portal** using **synthetic data only**.

> **Disclaimer:** This project is an academic demonstration. It must never interact with the real KSEAB portal or real student records.

## Setup

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
playwright install chromium
python -m app.db init
```

## Running Both Servers

Start each server in its own terminal:

```bash
python run_app.py      # Main console & dashboard at http://127.0.0.1:5000/dashboard
python run_portal.py   # Mock portal at http://127.0.0.1:5001
```

## Running the Bot Standalone (with Seeded Demo Data)

```bash
python -m tools.seed_demo
# Reset mock portal DB between runs: http://localhost:5001/portal/reset

# Default interactive page mode (waits for headmaster to click VIEW / Submit):
python -m bot.bot --mode page

# Automatic mode (clicks VIEW and Submit automatically):
python -m bot.bot --mode auto

# Optional flags: --dry-run, --limit N, --fast, --headless
python -m tools.measure_bot
```

## Testing

```bash
python -m unittest discover -s tests -v
```

See [RUN_AND_TEST.md](RUN_AND_TEST.md) for the full step-by-step run and test guide (kept up to date whenever files change), and [SPEC.md](SPEC.md) for the teammate contract, dashboard architecture, database schema, CSV columns, and module signatures.
