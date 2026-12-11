"""Measurement script comparing portal.db against class_list.csv and run_log.

Run via: python -m tools.measure_bot
"""

from contextlib import closing
import csv
from pathlib import Path
import re

from app import config, db
from portal import db as portal_db

COMPARE_SATS_FIELDS = (
    "student_name",
    "gender",
    "dob",
    "category",
    "parent_name",
)
COMPARE_FORM_FIELDS = (
    "school_type",
    "mobile",
    "annual_income",
    "class7_percent",
)


def _values_equal(field_name: str, expected: str, actual: str) -> bool:
    exp = str(expected or "").strip()
    act = str(actual or "").strip()
    if field_name in ("annual_income", "class7_percent"):
        try:
            return float(exp) == float(act)
        except ValueError:
            return exp == act
    return exp == act


def measure_bot(
    csv_path: Path | None = None,
    db_path: Path | None = None,
    portal_db_path: Path | None = None,
) -> dict:
    """Compare submitted portal applications with class_list.csv and summarize run_log."""
    source_csv = Path(csv_path) if csv_path else config.CLASS_LIST_CSV
    class_rows = {}
    with source_csv.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            class_rows[row["sats_id"].strip()] = row

    submitted_apps = portal_db.list_applications(db_path=portal_db_path)
    exact_matches = 0
    mismatched_ids = []

    for app_row in submitted_apps:
        sats_id = app_row["sats_id"]
        csv_row = class_rows.get(sats_id)
        if csv_row is None:
            mismatched_ids.append((sats_id, "missing from class_list.csv"))
            continue

        diffs = []
        for field in COMPARE_SATS_FIELDS:
            if not _values_equal(field, csv_row[field], app_row["sats_data"].get(field, "")):
                diffs.append(field)
        for field in COMPARE_FORM_FIELDS:
            if not _values_equal(field, csv_row[field], app_row["form_data"].get(field, "")):
                diffs.append(field)

        if not diffs:
            exact_matches += 1
        else:
            mismatched_ids.append((sats_id, ", ".join(diffs)))

    with closing(db.get_connection(db_path)) as conn:
        latest_run = conn.execute(
            "SELECT run_id FROM run_log ORDER BY id DESC LIMIT 1"
        ).fetchone()
        run_id = latest_run["run_id"] if latest_run else None
        logs = []
        if run_id:
            logs = conn.execute(
                "SELECT * FROM run_log WHERE run_id = ? ORDER BY id ASC",
                (run_id,),
            ).fetchall()

    first_try_count = sum(1 for r in logs if r["outcome"] == "FIRST_TRY_OK")
    retry_count = sum(1 for r in logs if r["outcome"] == "RETRY_OK")
    needs_review_count = sum(1 for r in logs if r["outcome"] == "NEEDS_REVIEW")

    timings = []
    for r in logs:
        if r["outcome"] in ("FIRST_TRY_OK", "RETRY_OK", "NEEDS_REVIEW", "DRY_RUN_OK"):
            match = re.search(r"seconds=([0-9]+\.[0-9]+)", r["detail"] or "")
            if match:
                timings.append(float(match.group(1)))

    avg_seconds = (sum(timings) / len(timings)) if timings else 0.0

    return {
        "submitted_total": len(submitted_apps),
        "exact_matches": exact_matches,
        "mismatched": mismatched_ids,
        "latest_run_id": run_id,
        "first_try_ok": first_try_count,
        "retry_ok": retry_count,
        "needs_review": needs_review_count,
        "avg_seconds_per_student": round(avg_seconds, 2),
    }


if __name__ == "__main__":
    stats = measure_bot()
    print("=== Bot Measurement Report ===")
    print(f"Latest run_id           : {stats['latest_run_id']}")
    print(f"Submitted in portal.db  : {stats['submitted_total']}")
    print(f"Exact class-list matches: {stats['exact_matches']} / {stats['submitted_total']}")
    if stats["mismatched"]:
        print(f"Mismatched records      : {stats['mismatched']}")
    print(f"First-try submissions   : {stats['first_try_ok']}")
    print(f"Retry submissions       : {stats['retry_ok']}")
    print(f"Needs review            : {stats['needs_review']}")
    print(f"Avg seconds per student : {stats['avg_seconds_per_student']:.2f}s")
