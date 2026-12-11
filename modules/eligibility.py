"""NMMS eligibility checker module."""

from pathlib import Path

from app import config, db

REQUIRED_ELIGIBILITY_FIELDS = (
    "student_name",
    "dob",
    "category",
    "annual_income",
    "class7_percent",
    "school_type",
)


def _is_missing(value) -> bool:
    if value is None:
        return True
    if isinstance(value, str) and not value.strip():
        return True
    return False


def _evaluate_student(student: dict, rules: dict) -> tuple[str, str]:
    """Return (eligibility_result, eligibility_reason) for one student."""
    missing = [
        field for field in REQUIRED_ELIGIBILITY_FIELDS if _is_missing(student.get(field))
    ]
    if missing:
        return (
            "DETAILS_MISSING",
            f"Missing required details: {', '.join(missing)}",
        )

    max_income = float(rules["max_income"])
    min_pct_general = float(rules["min_class7_percent"])
    min_pct_sc_st = float(rules["min_class7_percent_sc_st"])
    allowed_schools = {str(s).strip().lower() for s in rules["allowed_school_types"]}
    excluded_schools = {str(s).strip().lower() for s in rules["excluded_school_types"]}

    reasons: list[str] = []

    try:
        income = float(student["annual_income"])
    except (TypeError, ValueError):
        return ("DETAILS_MISSING", "Invalid annual_income value")

    try:
        percent = float(student["class7_percent"])
    except (TypeError, ValueError):
        return ("DETAILS_MISSING", "Invalid class7_percent value")

    category = str(student["category"]).strip().upper()
    school_type = str(student["school_type"]).strip().lower()

    if income > max_income:
        reasons.append(
            f"Annual income {int(income)} exceeds limit of {int(max_income)}"
        )

    required_pct = min_pct_sc_st if category in ("SC", "ST") else min_pct_general
    if percent < required_pct:
        reasons.append(
            f"Class 7 percentage {percent}% is below required {required_pct}% for {category}"
        )

    if school_type in excluded_schools or school_type not in allowed_schools:
        reasons.append(f"School type '{school_type}' is not eligible for NMMS")

    if reasons:
        return ("NOT_ELIGIBLE", "; ".join(reasons))

    return ("READY", "Meets all NMMS eligibility criteria")


def run_checks(
    db_path: Path | None = None, settings_path: Path | None = None
) -> dict:
    """Check NMMS eligibility rules from settings.yaml for all students.

    Reads:
        Eligibility rules via ``app.config.load_settings()`` and student
        records via ``app.db.list_students()``.
    Writes:
        Updates ``eligibility_result`` (``READY``, ``DETAILS_MISSING``, or
        ``NOT_ELIGIBLE``) and ``eligibility_reason`` via ``app.db.update_student``.
        Calls ``app.db.refresh_ready(sats_id)`` after updating each student.
    Status set:
        Sets status to ``CHECKED`` before calling ``app.db.refresh_ready(sats_id)``
        (which promotes to ``READY`` if ``photo_ok`` and ``signature_ok`` are also 1).

    Returns:
        dict: ``{"READY": int, "DETAILS_MISSING": int, "NOT_ELIGIBLE": int}``
    """
    settings = config.load_settings(settings_path=settings_path)
    rules = settings["eligibility"]

    counts = {
        "READY": 0,
        "DETAILS_MISSING": 0,
        "NOT_ELIGIBLE": 0,
    }

    for student in db.list_students(db_path=db_path):
        sats_id = student["sats_id"]
        result, reason = _evaluate_student(student, rules)
        counts[result] += 1

        update_fields = {
            "eligibility_result": result,
            "eligibility_reason": reason,
        }
        if student.get("status") != db.STATUS_SUBMITTED:
            update_fields["status"] = db.STATUS_CHECKED

        db.update_student(sats_id, db_path=db_path, **update_fields)
        db.refresh_ready(sats_id, db_path=db_path)

    return counts
