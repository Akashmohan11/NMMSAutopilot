# NMMS Autopilot — Teammate Contract (`SPEC.md`)

A 5-minute contract for building modules against the NMMS Autopilot foundation.
**Demo safety rule:** This prototype runs **only** on the local Mock Portal (`http://localhost:5001`) with synthetic data. Never connect to the real KSEAB portal or use real student data.

---

## 1. Architecture Rule (Read First)

**Modules NEVER import or call each other.**
Every module (`intake`, `eligibility`, `images`, `sms`, `bot`) only reads and writes state through `app/db.py` and reads rules from `app/config.py` (`settings.yaml`). Never hard-code eligibility numbers, image limits, or portal credentials, and never write raw SQL outside `app/db.py`.

---

## 2. Project Layout & Dashboard Files

```text
nmms-autopilot/
  SPEC.md, README.md, requirements.txt, settings.yaml
  run_app.py              # Main console & dashboard (port 5000)
  run_portal.py           # Mock KSEAB portal (port 5001)
  app/
    __init__.py, config.py, db.py, routes.py
    dashboard.py          # Dashboard routes + /api/summary JSON endpoint
    pipeline.py           # Pipeline panel POST routes calling modules/* and bot/bot.py
    templates/index.html
    templates/dashboard/  # base.html, index.html, _pipeline.html, student_detail.html,
                          # needs_review.html, import_errors.html, runs.html, run_detail.html
    static/               # style.css, dashboard.css
  modules/                # intake.py, eligibility.py, images.py, sms.py (teammate-owned)
  bot/                    # bot.py, field_map.py
  portal/                 # Mock portal Flask app, fields.py, db.py, routes.py, portal.db
  tools/                  # seed_demo.py, measure_bot.py
  data/                   # class_list.csv, sats_master.csv, photos/, signatures/, processed/, bot_screenshots/, autopilot.db
  tests/                  # unittest suite (test_foundation.py, test_bot.py, test_dashboard.py)
```

**Dashboard ownership:** All dashboard routes live in `app/dashboard.py`, pipeline glue routes in `app/pipeline.py`, dashboard templates in `app/templates/dashboard/` (pipeline partial at `app/templates/dashboard/_pipeline.html`), and dashboard CSS in `app/static/dashboard.css`. `app/routes.py` only holds `/` and `/health`.

---

## 3. Student Statuses & Who Sets Them

Exact `students.status` strings used across all modules:

| Status | Set By | Meaning |
| :--- | :--- | :--- |
| `IMPORTED` | `modules/intake.py` | Row imported from `class_list.csv` |
| `CHECKED` | `modules/eligibility.py` | Eligibility checked (`eligibility_result` updated) |
| `FILES_READY` | `modules/images.py` | Photo and signature validated/processed |
| `READY` | `app/db.py` (`refresh_ready`) | **Only** when `eligibility_result == 'READY'` AND `photo_ok == 1` AND `signature_ok == 1` |
| `SUBMITTED` | `bot/bot.py` | Application submitted and accepted by Mock Portal |
| `NEEDS_REVIEW` | `bot/bot.py` | SATS mismatch or portal validation failure |

**Mandatory rule:** After updating a student, `intake`, `eligibility`, and `images` MUST call `app.db.refresh_ready(sats_id)`.

---

## 4. Database Schema (`data/autopilot.db`)

Initialize with `python -m app.db init`.

- **`students`**: `sats_id` (PK/UNIQUE), `student_name`, `gender`, `dob`, `category` (`GEN`/`OBC`/`SC`/`ST`), `parent_name`, `mobile`, `annual_income`, `class7_percent`, `school_type`, `photo_file`, `signature_file`, `photo_ok` (`0/1`), `signature_ok` (`0/1`), `eligibility_result` (`READY`/`DETAILS_MISSING`/`NOT_ELIGIBLE`), `eligibility_reason`, `status`, `updated_at`
- **`import_errors`**: `id`, `row_number`, `sats_id`, `reason`
- **`sms_log`**: `id`, `sats_id`, `language` (`en`/`kn`), `stage`, `message`, `created_at`
- **`run_log`**: `id`, `run_id`, `sats_id`, `step`, `outcome`, `detail`, `created_at`

Helper functions in `app/db.py`:
- Writes/core: `init_db`, `upsert_student`, `get_student`, `list_students`, `update_student`, `refresh_ready`, `add_import_error`, `add_sms`, `add_run_log`, `students_by_status`
- Dashboard reads: `list_import_errors`, `list_sms`, `list_run_logs`, `list_runs`, `get_current_run_status`, `get_summary_counts`

---

## 5. CSV Contracts

- **`data/class_list.csv`** (exact column order):
  `sats_id, student_name, gender, dob, category, parent_name, mobile, annual_income, class7_percent, school_type, photo_file, signature_file`
- **`data/sats_master.csv`** (fields Sl. No. 1 to 11 fetched by the Mock Portal):
  `udise_code, school_pincode, school_name, district_name, block_name, sats_id, student_name, gender, dob, category, parent_name`
  *(Row `108000004` intentionally has a `parent_name` mismatch to test SATS mismatch handling.)*

---

## 6. Settings Keys (`settings.yaml`)

- `eligibility`: `max_income`, `min_class7_percent`, `min_class7_percent_sc_st`, `allowed_school_types`, `excluded_school_types`, `required_class`
- `images`: `format`, `photo.min_kb`, `photo.max_kb`, `signature.min_kb`, `signature.max_kb`
- `portal`: `base_url`, `udise_code`, `password`, `otp`
- `bot_defaults`: demo fallback values for school fields 12–31 without columns in `students`
- `bot`: `slow_mo_ms` (default `400`), `highlight_ms` (default `900`)

---

## 7. Module & Bot Signatures

- `modules/intake.py`: `import_class_list(csv_path) -> dict` (`{"imported": int, "errors": int}`)
- `modules/eligibility.py`: `run_checks() -> dict` (`{"READY": int, "DETAILS_MISSING": int, "NOT_ELIGIBLE": int}`)
- `modules/images.py`: `process_student(sats_id) -> bool` and `process_all() -> dict`
- `modules/sms.py`: `generate_messages(stage) -> int`
  - Stages: `ELIGIBLE_NOT_APPLIED`, `DOCUMENT_MISSING`, `SUBMITTED`, `ADMIT_CARD_READY`, `EXAM_REMINDER`
  - Languages: `en`, `kn`
- `bot/bot.py`: `run_bot(dry_run=False, page=None, limit=None, headless=False, db_path=None, mode="page", fast=False) -> dict`
  - Modes: `"page"` (default: highlights filled fields, shows page banner, waits for headmaster to click Next/Submit, logs `HEADMASTER_EDITED` on manual changes) or `"auto"` (submits automatically).
  - Never reads, types, or stores the password or OTP.

---

## 8. Main App Routes (Port 5000)

- `/` and `/health` (`app/routes.py`)
- Dashboard (`app/dashboard.py`): `/dashboard`, `/api/summary`, `/student/<sats_id>`, `/processed-file/<filename>`, `/needs-review`, `/import-errors`, `/runs`, `/runs/<run_id>`
- Pipeline (`app/pipeline.py`): `POST /pipeline/intake`, `POST /pipeline/eligibility`, `POST /pipeline/images`, `POST /pipeline/sms`, `POST /pipeline/bot`

---

## 9. Running Both Servers

```bash
python -m app.db init    # Create data/autopilot.db
python run_app.py        # Main app + dashboard on http://127.0.0.1:5000
python run_portal.py     # Mock KSEAB portal on http://127.0.0.1:5001
```

Reset the Mock Portal database between runs via `GET` or `POST` `/portal/reset`.
