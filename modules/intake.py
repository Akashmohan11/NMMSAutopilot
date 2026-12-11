"""Class list CSV/XLSX import module."""

import csv
from datetime import date, datetime
import math
from pathlib import Path
import re

from app import db

REQUIRED_COLUMNS = (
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
)

VALID_CATEGORIES = ("GEN", "OBC", "SC", "ST")


def _clean_str(value) -> str:
    """Convert a cell value to a stripped string."""
    if value is None:
        return ""
    return str(value).strip()


def _normalize_mobile(raw: str) -> str | None:
    """Strip spaces, +91, and leading 0; return 10-digit string or None."""
    cleaned = re.sub(r"[\s\-()]+", "", raw)
    if cleaned.startswith("+91"):
        cleaned = cleaned[3:]
    elif cleaned.startswith("91") and len(cleaned) == 12:
        cleaned = cleaned[2:]
    cleaned = cleaned.lstrip("0")
    if len(cleaned) == 10 and cleaned.isdigit():
        return cleaned
    return None


def _parse_dob(raw) -> str | None:
    """Parse DOB into YYYY-MM-DD or return None if invalid."""
    if isinstance(raw, datetime):
        return raw.strftime("%Y-%m-%d")
    if isinstance(raw, date):
        return raw.strftime("%Y-%m-%d")
    text = _clean_str(raw)
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            parsed = datetime.strptime(text, fmt)
            return parsed.strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def _parse_income(raw) -> int | None:
    """Parse non-negative integer annual_income or return None."""
    text = _clean_str(raw)
    if not text:
        return None
    try:
        num = float(text)
    except ValueError:
        return None
    if not math.isfinite(num) or num < 0 or not num.is_integer():
        return None
    return int(num)


def _parse_percent(raw) -> float | None:
    """Parse class7_percent within [0, 100] or return None."""
    text = _clean_str(raw)
    if not text:
        return None
    try:
        num = float(text)
    except ValueError:
        return None
    if not math.isfinite(num) or num < 0 or num > 100:
        return None
    return num


def _iter_rows(file_path: Path) -> list[tuple[int, dict]]:
    """Read rows as (1-based_row_number, dict) from .csv or .xlsx."""
    suffix = file_path.suffix.lower()
    if suffix == ".csv":
        with file_path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            return [(idx, dict(row)) for idx, row in enumerate(reader, start=2)]
    if suffix in (".xlsx", ".xlsm"):
        try:
            import openpyxl
        except ImportError as exc:
            raise ImportError(
                "openpyxl is required to import .xlsx files"
            ) from exc

        wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
        try:
            ws = wb.active
            rows_iter = ws.iter_rows(values_only=True)
            header_row = next(rows_iter, None)
            if not header_row:
                return []
            headers = [_clean_str(h) for h in header_row]
            result: list[tuple[int, dict]] = []
            for idx, values in enumerate(rows_iter, start=2):
                if values is None or all(v is None or _clean_str(v) == "" for v in values):
                    continue
                row_dict = {
                    headers[i]: values[i] if i < len(values) else None
                    for i in range(len(headers))
                    if headers[i]
                }
                result.append((idx, row_dict))
            return result
        finally:
            wb.close()
    raise ValueError(f"Unsupported file format: {suffix}. Expected .csv or .xlsx")


def import_class_list(
    csv_path: Path | str, db_path: Path | None = None
) -> dict:
    """Import a Class 8 student CSV/XLSX into the students table.

    Reads:
        The CSV or XLSX file at ``csv_path`` (columns defined in SPEC.md).
    Writes:
        Valid rows into ``students`` via ``app.db.upsert_student``,
        and invalid rows into ``import_errors`` via ``app.db.add_import_error``.
        Calls ``app.db.refresh_ready(sats_id)`` after importing each student.
    Status set:
        Sets student status to ``IMPORTED`` for each newly imported row.

    Returns:
        dict: ``{"imported": int, "errors": int}``
    """
    path = Path(csv_path)
    if not path.is_file():
        raise FileNotFoundError(f"Class list file not found: {path}")

    rows = _iter_rows(path)
    imported = 0
    errors = 0
    seen_sats_ids: set[str] = set()

    for row_number, raw_row in rows:
        row_errors: list[str] = []

        # Check required fields for missing values
        cleaned = {col: _clean_str(raw_row.get(col)) for col in REQUIRED_COLUMNS}
        missing = [col for col in REQUIRED_COLUMNS if not cleaned[col]]
        if missing:
            row_errors.append(f"Missing required field(s): {', '.join(missing)}")

        sats_id = cleaned["sats_id"]
        if sats_id:
            if sats_id in seen_sats_ids:
                row_errors.append("Duplicate SATS ID in file")
            else:
                seen_sats_ids.add(sats_id)
            if db.get_student(sats_id, db_path=db_path) is not None:
                row_errors.append("Duplicate SATS ID already in database")

        mobile = None
        if cleaned["mobile"]:
            mobile = _normalize_mobile(cleaned["mobile"])
            if mobile is None:
                row_errors.append("Invalid mobile (must be 10 digits)")

        dob = None
        if cleaned["dob"]:
            dob = _parse_dob(raw_row.get("dob"))
            if dob is None:
                row_errors.append("Invalid dob (expected YYYY-MM-DD)")

        category = cleaned["category"].upper()
        if cleaned["category"] and category not in VALID_CATEGORIES:
            row_errors.append(
                f"Invalid category '{cleaned['category']}' (must be GEN, OBC, SC, or ST)"
            )

        annual_income = None
        if cleaned["annual_income"]:
            annual_income = _parse_income(raw_row.get("annual_income"))
            if annual_income is None:
                row_errors.append("Invalid annual_income (must be non-negative integer)")

        class7_percent = None
        if cleaned["class7_percent"]:
            class7_percent = _parse_percent(raw_row.get("class7_percent"))
            if class7_percent is None:
                row_errors.append("Invalid class7_percent (must be between 0 and 100)")

        if row_errors:
            db.add_import_error(
                row_number=row_number,
                sats_id=sats_id or None,
                reason="; ".join(row_errors),
                db_path=db_path,
            )
            errors += 1
            continue

        db.upsert_student(
            {
                "sats_id": sats_id,
                "student_name": cleaned["student_name"],
                "gender": cleaned["gender"],
                "dob": dob,
                "category": category,
                "parent_name": cleaned["parent_name"],
                "mobile": mobile,
                "annual_income": annual_income,
                "class7_percent": class7_percent,
                "school_type": cleaned["school_type"],
                "photo_file": cleaned["photo_file"],
                "signature_file": cleaned["signature_file"],
                "status": db.STATUS_IMPORTED,
            },
            db_path=db_path,
        )
        db.refresh_ready(sats_id, db_path=db_path)
        imported += 1

    return {"imported": imported, "errors": errors}
