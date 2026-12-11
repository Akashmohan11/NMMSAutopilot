"""SQLite database initialization and helper functions for NMMS Autopilot.

All modules read and write application state exclusively through these helpers.
Run ``python -m app.db init`` to create or verify ``data/autopilot.db``.
"""

from contextlib import contextmanager
import csv
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import sys

from app import config

STATUS_IMPORTED = "IMPORTED"
STATUS_CHECKED = "CHECKED"
STATUS_FILES_READY = "FILES_READY"
STATUS_READY = "READY"
STATUS_SUBMITTED = "SUBMITTED"
STATUS_NEEDS_REVIEW = "NEEDS_REVIEW"

VALID_STATUSES = (
    STATUS_IMPORTED,
    STATUS_CHECKED,
    STATUS_FILES_READY,
    STATUS_READY,
    STATUS_SUBMITTED,
    STATUS_NEEDS_REVIEW,
)

STUDENT_COLUMNS = (
    "sats_id",
    "student_name",
    "gender",
    "dob",
    "category",
    "parent_name",
    "mobile",
    "annual_income",
    "class7_percent",
    "school_type",
    "photo_file",
    "signature_file",
    "photo_ok",
    "signature_ok",
    "eligibility_result",
    "eligibility_reason",
    "status",
    "updated_at",
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Open a SQLite connection with Row factory enabled."""
    target = Path(db_path) if db_path else config.DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target))
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def _db_session(db_path: Path | None = None):
    """Context manager that commits/rolls back and always closes the connection."""
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | None = None) -> Path:
    """Create all tables in autopilot.db if they do not already exist."""
    target = Path(db_path) if db_path else config.DB_PATH
    with _db_session(target) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS students (
                sats_id TEXT PRIMARY KEY NOT NULL,
                student_name TEXT,
                gender TEXT,
                dob TEXT,
                category TEXT,
                parent_name TEXT,
                mobile TEXT,
                annual_income INTEGER,
                class7_percent REAL,
                school_type TEXT,
                photo_file TEXT,
                signature_file TEXT,
                photo_ok INTEGER NOT NULL DEFAULT 0,
                signature_ok INTEGER NOT NULL DEFAULT 0,
                eligibility_result TEXT,
                eligibility_reason TEXT,
                status TEXT NOT NULL DEFAULT 'IMPORTED',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS import_errors (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                row_number INTEGER NOT NULL,
                sats_id TEXT,
                reason TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sms_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sats_id TEXT NOT NULL,
                language TEXT NOT NULL,
                stage TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS run_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                sats_id TEXT,
                step TEXT NOT NULL,
                outcome TEXT NOT NULL,
                detail TEXT,
                created_at TEXT NOT NULL
            );
            """
        )
    return target


def upsert_student(student_data: dict, db_path: Path | None = None) -> None:
    """Insert or update a student row using validated column names."""
    payload = {k: v for k, v in student_data.items() if k in STUDENT_COLUMNS}
    if "sats_id" not in payload or not payload["sats_id"]:
        raise ValueError("sats_id is required")

    payload.setdefault("photo_ok", 0)
    payload.setdefault("signature_ok", 0)
    payload.setdefault("status", STATUS_IMPORTED)
    payload["updated_at"] = _utc_now()

    columns = list(payload.keys())
    placeholders = ", ".join(["?"] * len(columns))
    col_list = ", ".join(columns)
    update_clauses = ", ".join(
        f"{col} = excluded.{col}" for col in columns if col != "sats_id"
    )
    values = [payload[col] for col in columns]

    sql = (
        f"INSERT INTO students ({col_list}) VALUES ({placeholders}) "
        f"ON CONFLICT(sats_id) DO UPDATE SET {update_clauses}"
    )
    with _db_session(db_path) as conn:
        conn.execute(sql, values)


def get_student(sats_id: str, db_path: Path | None = None) -> dict | None:
    """Return one student record as a dict, or None if not found."""
    with _db_session(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM students WHERE sats_id = ?", (str(sats_id),)
        ).fetchone()
    return dict(row) if row else None


def list_students(
    status: str | None = None, db_path: Path | None = None
) -> list[dict]:
    """Return all students, optionally filtered by status, ordered by sats_id."""
    with _db_session(db_path) as conn:
        if status is not None:
            rows = conn.execute(
                "SELECT * FROM students WHERE status = ? ORDER BY sats_id",
                (status,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM students ORDER BY sats_id"
            ).fetchall()
    return [dict(row) for row in rows]


def update_student(
    sats_id: str, db_path: Path | None = None, **fields
) -> bool:
    """Update specific columns on an existing student. Returns True if a row changed."""
    allowed = {k: v for k, v in fields.items() if k in STUDENT_COLUMNS and k != "sats_id"}
    if not allowed:
        return False

    allowed["updated_at"] = _utc_now()
    set_clause = ", ".join(f"{col} = ?" for col in allowed)
    values = list(allowed.values()) + [str(sats_id)]

    with _db_session(db_path) as conn:
        cursor = conn.execute(
            f"UPDATE students SET {set_clause} WHERE sats_id = ?",
            values,
        )
        return cursor.rowcount > 0


def refresh_ready(sats_id: str, db_path: Path | None = None) -> bool:
    """Apply the READY rule for one student.

    A student becomes READY only when:
    - eligibility_result == 'READY'
    - photo_ok == 1
    - signature_ok == 1

    Students already marked SUBMITTED are left unchanged.
    Returns True if the student's status is READY after the check.
    """
    with _db_session(db_path) as conn:
        row = conn.execute(
            "SELECT eligibility_result, photo_ok, signature_ok, status "
            "FROM students WHERE sats_id = ?",
            (str(sats_id),),
        ).fetchone()
        if row is None:
            return False

        if row["status"] == STATUS_SUBMITTED:
            return False

        is_ready = (
            row["eligibility_result"] == "READY"
            and int(row["photo_ok"] or 0) == 1
            and int(row["signature_ok"] or 0) == 1
        )
        if is_ready:
            if row["status"] != STATUS_READY:
                conn.execute(
                    "UPDATE students SET status = ?, updated_at = ? WHERE sats_id = ?",
                    (STATUS_READY, _utc_now(), str(sats_id)),
                )
            return True

        if row["status"] == STATUS_READY:
            fallback = (
                STATUS_CHECKED if row["eligibility_result"] else STATUS_IMPORTED
            )
            conn.execute(
                "UPDATE students SET status = ?, updated_at = ? WHERE sats_id = ?",
                (fallback, _utc_now(), str(sats_id)),
            )
        return False


def add_import_error(
    row_number: int,
    sats_id: str | None,
    reason: str,
    db_path: Path | None = None,
) -> int:
    """Record a CSV import validation error and return the inserted row id."""
    with _db_session(db_path) as conn:
        cursor = conn.execute(
            "INSERT INTO import_errors (row_number, sats_id, reason) VALUES (?, ?, ?)",
            (int(row_number), sats_id, str(reason)),
        )
        return int(cursor.lastrowid)


def add_sms(
    sats_id: str,
    language: str,
    stage: str,
    message: str,
    db_path: Path | None = None,
) -> int:
    """Insert a simulated SMS notification into sms_log."""
    with _db_session(db_path) as conn:
        cursor = conn.execute(
            "INSERT INTO sms_log (sats_id, language, stage, message, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (str(sats_id), str(language), str(stage), str(message), _utc_now()),
        )
        return int(cursor.lastrowid)


def add_run_log(
    run_id: str,
    sats_id: str | None,
    step: str,
    outcome: str,
    detail: str = "",
    db_path: Path | None = None,
) -> int:
    """Append an execution log entry for a bot or pipeline run."""
    with _db_session(db_path) as conn:
        cursor = conn.execute(
            "INSERT INTO run_log (run_id, sats_id, step, outcome, detail, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (str(run_id), sats_id, str(step), str(outcome), str(detail), _utc_now()),
        )
        return int(cursor.lastrowid)


def students_by_status(
    status: str | None = None, db_path: Path | None = None
) -> dict[str, list[dict]] | list[dict]:
    """Return students grouped by status, or a list for a specific status."""
    if status is not None:
        return list_students(status=status, db_path=db_path)

    grouped: dict[str, list[dict]] = {st: [] for st in VALID_STATUSES}
    for student in list_students(db_path=db_path):
        st = student["status"]
        grouped.setdefault(st, []).append(student)
    return grouped


def list_import_errors(db_path: Path | None = None) -> list[dict]:
    """Return all CSV import errors ordered by id."""
    with _db_session(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM import_errors ORDER BY id ASC"
        ).fetchall()
    return [dict(row) for row in rows]


def list_sms(
    sats_id: str | None = None, db_path: Path | None = None
) -> list[dict]:
    """Return simulated SMS logs, optionally filtered by sats_id."""
    with _db_session(db_path) as conn:
        if sats_id is not None:
            rows = conn.execute(
                "SELECT * FROM sms_log WHERE sats_id = ? ORDER BY id DESC",
                (str(sats_id),),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM sms_log ORDER BY id DESC"
            ).fetchall()
    return [dict(row) for row in rows]


def list_run_logs(
    run_id: str | None = None,
    sats_id: str | None = None,
    db_path: Path | None = None,
) -> list[dict]:
    """Return run_log entries filtered optionally by run_id and/or sats_id."""
    clauses = []
    params: list[str] = []
    if run_id is not None:
        clauses.append("run_id = ?")
        params.append(str(run_id))
    if sats_id is not None:
        clauses.append("sats_id = ?")
        params.append(str(sats_id))

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"SELECT * FROM run_log {where} ORDER BY id ASC"
    with _db_session(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]


def list_runs(db_path: Path | None = None) -> list[dict]:
    """Summarize past and current bot runs from run_log, newest first."""
    with _db_session(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM run_log ORDER BY id ASC"
        ).fetchall()

    runs_map: dict[str, dict] = {}
    order: list[str] = []
    for raw in rows:
        row = dict(raw)
        rid = row["run_id"]
        if rid not in runs_map:
            order.append(rid)
            runs_map[rid] = {
                "run_id": rid,
                "started_at": row["created_at"],
                "ended_at": None,
                "state": "running",
                "mode": "",
                "submitted": 0,
                "first_try_ok": 0,
                "retry_ok": 0,
                "needs_review": 0,
                "skipped": 0,
                "dry_run_ok": 0,
                "headmaster_edited": 0,
                "entries": 0,
            }

        summary = runs_map[rid]
        summary["entries"] += 1
        outcome = row["outcome"]
        detail = row["detail"] or ""

        if row["step"] == "run_start" and "mode=" in detail:
            for part in detail.split(";"):
                part = part.strip()
                if part.startswith("mode="):
                    summary["mode"] = part.split("=", 1)[1]
        elif row["step"] == "run_end" or outcome == "DONE":
            summary["state"] = "done"
            summary["ended_at"] = row["created_at"]
        elif outcome == "FIRST_TRY_OK":
            summary["first_try_ok"] += 1
            summary["submitted"] += 1
        elif outcome == "RETRY_OK":
            summary["retry_ok"] += 1
            summary["submitted"] += 1
        elif outcome == "NEEDS_REVIEW":
            summary["needs_review"] += 1
        elif outcome == "SKIPPED_ALREADY_SUBMITTED":
            summary["skipped"] += 1
        elif outcome == "DRY_RUN_OK":
            summary["dry_run_ok"] += 1
        elif outcome == "HEADMASTER_EDITED":
            summary["headmaster_edited"] += 1

    return [runs_map[rid] for rid in reversed(order)]


def get_current_run_status(db_path: Path | None = None) -> dict:
    """Return live progress for the latest run_id in run_log."""
    idle = {
        "state": "idle",
        "run_id": None,
        "current_student": None,
        "current_page": None,
        "waiting_for_headmaster": False,
    }
    with _db_session(db_path) as conn:
        latest = conn.execute(
            "SELECT run_id FROM run_log ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if latest is None:
            return idle
        rid = latest["run_id"]
        rows = conn.execute(
            "SELECT * FROM run_log WHERE run_id = ? ORDER BY id DESC",
            (rid,),
        ).fetchall()

    if not rows:
        return idle

    newest = dict(rows[0])
    if newest["step"] == "run_end" or newest["outcome"] == "DONE":
        idle["run_id"] = rid
        return idle

    current_student = newest["sats_id"]
    current_page = None
    for part in (newest["detail"] or "").split(";"):
        part = part.strip()
        if part.startswith("page="):
            current_page = part.split("=", 1)[1]
        elif part.startswith("student=") and not current_student:
            current_student = part.split("=", 1)[1]

    return {
        "state": "running",
        "run_id": rid,
        "current_student": current_student,
        "current_page": current_page,
        "waiting_for_headmaster": newest["outcome"] == "WAITING_FOR_HEADMASTER",
    }


def get_school_map(sats_master_path: Path | None = None) -> dict[str, str]:
    """Map sats_id -> school_name from data/sats_master.csv."""
    master_path = Path(sats_master_path) if sats_master_path else config.SATS_MASTER_CSV
    if not master_path.is_file():
        return {}
    mapping: dict[str, str] = {}
    with master_path.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            sid = (row.get("sats_id") or "").strip()
            school = (row.get("school_name") or "").strip()
            if sid:
                mapping[sid] = school or "Unknown School"
    return mapping


def get_school_summary(
    db_path: Path | None = None, sats_master_path: Path | None = None
) -> list[dict]:
    """Return school-wise Ready / Submitted / Pending counts derived from sats_master.csv."""
    school_map = get_school_map(sats_master_path=sats_master_path)
    by_school: dict[str, dict] = {}
    for student in list_students(db_path=db_path):
        school = school_map.get(student["sats_id"], "Unknown School")
        entry = by_school.setdefault(
            school,
            {
                "school_name": school,
                "ready": 0,
                "submitted": 0,
                "pending": 0,
                "total": 0,
            },
        )
        entry["total"] += 1
        st = student["status"]
        if st == STATUS_READY:
            entry["ready"] += 1
        elif st == STATUS_SUBMITTED:
            entry["submitted"] += 1
        else:
            entry["pending"] += 1
    return sorted(by_school.values(), key=lambda item: item["school_name"])


def get_summary_counts(db_path: Path | None = None) -> dict:
    """Return counts by student status, eligibility_result, import_errors, and schools."""
    students = list_students(db_path=db_path)
    status_counts = {st: 0 for st in VALID_STATUSES}
    elig_counts = {
        "READY": 0,
        "DETAILS_MISSING": 0,
        "NOT_ELIGIBLE": 0,
    }

    for student in students:
        st = student["status"]
        if st in status_counts:
            status_counts[st] += 1
        elig = student.get("eligibility_result")
        if elig in elig_counts:
            elig_counts[elig] += 1

    with _db_session(db_path) as conn:
        err_row = conn.execute("SELECT COUNT(*) AS cnt FROM import_errors").fetchone()
        err_count = int(err_row["cnt"]) if err_row else 0

    return {
        "total_students": len(students),
        "status": status_counts,
        "eligibility": elig_counts,
        "import_errors": err_count,
        "schools": get_school_summary(db_path=db_path),
    }


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "init":
        db_file = init_db()
        print(f"Initialized database at {db_file}")
    else:
        print("Usage: python -m app.db init")
        sys.exit(1)
