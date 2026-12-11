"""SQLite database initialization and helper functions for NMMS Autopilot.

All modules read and write application state exclusively through these helpers.
Run ``python -m app.db init`` to create or verify ``data/autopilot.db``.
"""

from contextlib import contextmanager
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


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "init":
        db_file = init_db()
        print(f"Initialized database at {db_file}")
    else:
        print("Usage: python -m app.db init")
        sys.exit(1)
