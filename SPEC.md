# NMMS Autopilot — Teammate Contract (`SPEC.md`)

A 5-minute contract for building modules against the NMMS Autopilot foundation.
**Demo safety rule:** This prototype runs **only** on the local Mock Portal (`http://localhost:5001`) with synthetic data. Never connect to the real KSEAB portal or use real student data.

---

## 1. Architecture Rule (Read First)

**Modules NEVER import or call each other.**
Every module (`intake`, `eligibility`, `images`, `sms`, `bot`) only reads and writes state through `app/db.py` and reads rules from `app/config.py` (`settings.yaml`). Never hard-code eligibility numbers, image limits, or portal credentials, and never write raw SQL outside `app/db.py`.

---

## 2. Project Layout

```text
nmms-autopilot/
  SPEC.md, README.md, requirements.txt, settings.yaml
  run_app.py              # Main console (port 5000)
  run_portal.py           # Mock KSEAB portal (port 5001)
  app/                    # __init__.py, config.py, db.py, routes.py, templates/, static/
  modules/                # intake.py, eligibility.py, images.py, sms.py (teammate-owned)
  bot/                    # bot.py (Playwright automation, built next)
  portal/                 # Mock portal Flask app, fields.py, db.py, routes.py, portal.db
  data/                   # class_list.csv, sats_master.csv, photos/, signatures/, processed/, autopilot.db
  tests/                  # unittest suite
```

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

Helper functions in `app/db.py`: `init_db`, `upsert_student`, `get_student`, `list_students`, `update_student`, `refresh_ready`, `add_import_error`, `add_sms`, `add_run_log`, `students_by_status`.

---

## 5. CSV Contracts

- **`data/class_list.csv`** (exact column order):
  `sats_id, student_name, gender, dob, category, parent_name, mobile, annual_income, class7_percent, school_type, photo_file, signature_file`
- **`data/sats_master.csv`** (fields Sl. No. 1 to 11 fetched by the Mock Portal):
  `udise_code, school_pincode, school_name, district_name, block_name, sats_id, student_name, gender, dob, category, parent_name`
  *(Row `108000004` intentionally has a `parent_name` mismatch to test SATS mismatch handling.)*

---

## 6. Module & Bot Stub Signatures

- `modules/intake.py`: `import_class_list(csv_path) -> dict` (`{"imported": int, "errors": int}`)
- `modules/eligibility.py`: `run_checks() -> dict` (`{"READY": int, "DETAILS_MISSING": int, "NOT_ELIGIBLE": int}`)
- `modules/images.py`: `process_student(sats_id) -> bool` and `process_all() -> dict`
- `modules/sms.py`: `generate_messages(stage) -> int`
  - Stages: `ELIGIBLE_NOT_APPLIED`, `DOCUMENT_MISSING`, `SUBMITTED`, `ADMIT_CARD_READY`, `EXAM_REMINDER`
  - Languages: `en`, `kn`
- `bot/bot.py`: `run_bot(dry_run=False, page=None, limit=None) -> dict` *(Never read, type, or auto-fill the password or OTP; a human headmaster logs in and enters the OTP when `page` is `None`.)*

---

## 7. Running Both Servers

```bash
python -m app.db init    # Create data/autopilot.db
python run_app.py        # Main app on http://127.0.0.1:5000
python run_portal.py     # Mock KSEAB portal on http://127.0.0.1:5001
```

Reset the Mock Portal database between runs via `GET` or `POST` `/portal/reset`.
