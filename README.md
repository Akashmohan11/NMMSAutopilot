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
python -m app.db init
```

## Running

Start each server in its own terminal:

```bash
python run_app.py      # Main console at http://127.0.0.1:5000
python run_portal.py   # Mock portal at http://127.0.0.1:5001
```

## Testing

```bash
python -m unittest discover -s tests -v
```

See [SPEC.md](SPEC.md) for the full teammate contract, database schema, CSV columns, and stub signatures.
