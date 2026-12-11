"""SQLite helpers for the Mock KSEAB Portal (portal/portal.db)."""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

from app import config


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_portal_connection(db_path: Path | None = None) -> sqlite3.Connection:
    target = Path(db_path) if db_path else config.PORTAL_DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target))
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def _portal_session(db_path: Path | None = None):
    conn = get_portal_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_portal_db(db_path: Path | None = None) -> Path:
    target = Path(db_path) if db_path else config.PORTAL_DB_PATH
    with _portal_session(target) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS applications (
                sats_id TEXT PRIMARY KEY NOT NULL,
                student_name TEXT NOT NULL,
                sats_data_json TEXT NOT NULL,
                form_data_json TEXT NOT NULL,
                photo_filename TEXT NOT NULL,
                photo_size_bytes INTEGER NOT NULL,
                signature_filename TEXT NOT NULL,
                signature_size_bytes INTEGER NOT NULL,
                declaration_accepted INTEGER NOT NULL DEFAULT 1,
                submitted_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
    return target


def get_application(sats_id: str, db_path: Path | None = None) -> dict | None:
    with _portal_session(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM applications WHERE sats_id = ?", (str(sats_id),)
        ).fetchone()
    if row is None:
        return None
    record = dict(row)
    record["sats_data"] = json.loads(record["sats_data_json"])
    record["form_data"] = json.loads(record["form_data_json"])
    return record


def list_applications(db_path: Path | None = None) -> list[dict]:
    with _portal_session(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM applications ORDER BY submitted_at DESC, sats_id ASC"
        ).fetchall()
    results = []
    for row in rows:
        record = dict(row)
        record["sats_data"] = json.loads(record["sats_data_json"])
        record["form_data"] = json.loads(record["form_data_json"])
        results.append(record)
    return results


def save_application(
    sats_id: str,
    sats_data: dict,
    form_data: dict,
    photo_filename: str,
    photo_size_bytes: int,
    signature_filename: str,
    signature_size_bytes: int,
    db_path: Path | None = None,
) -> None:
    now = _utc_now()
    with _portal_session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO applications (
                sats_id, student_name, sats_data_json, form_data_json,
                photo_filename, photo_size_bytes,
                signature_filename, signature_size_bytes,
                declaration_accepted, submitted_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                str(sats_id),
                sats_data.get("student_name", ""),
                json.dumps(sats_data),
                json.dumps(form_data),
                photo_filename,
                int(photo_size_bytes),
                signature_filename,
                int(signature_size_bytes),
                now,
                now,
            ),
        )


def update_application(
    sats_id: str,
    form_data: dict,
    photo_filename: str | None = None,
    photo_size_bytes: int | None = None,
    signature_filename: str | None = None,
    signature_size_bytes: int | None = None,
    db_path: Path | None = None,
) -> bool:
    existing = get_application(sats_id, db_path=db_path)
    if existing is None:
        return False

    new_photo_name = photo_filename or existing["photo_filename"]
    new_photo_size = (
        photo_size_bytes if photo_size_bytes is not None else existing["photo_size_bytes"]
    )
    new_sig_name = signature_filename or existing["signature_filename"]
    new_sig_size = (
        signature_size_bytes
        if signature_size_bytes is not None
        else existing["signature_size_bytes"]
    )

    with _portal_session(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE applications
            SET form_data_json = ?,
                photo_filename = ?,
                photo_size_bytes = ?,
                signature_filename = ?,
                signature_size_bytes = ?,
                updated_at = ?
            WHERE sats_id = ?
            """,
            (
                json.dumps(form_data),
                new_photo_name,
                int(new_photo_size),
                new_sig_name,
                int(new_sig_size),
                _utc_now(),
                str(sats_id),
            ),
        )
        return cursor.rowcount > 0


def reset_portal_db(db_path: Path | None = None) -> None:
    with _portal_session(db_path) as conn:
        conn.execute("DELETE FROM applications")
