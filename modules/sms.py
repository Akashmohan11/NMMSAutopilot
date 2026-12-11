"""Simulated parent SMS generator module."""

from pathlib import Path

from app import db

VALID_STAGES = (
    "ELIGIBLE_NOT_APPLIED",
    "DOCUMENT_MISSING",
    "SUBMITTED",
    "ADMIT_CARD_READY",
    "EXAM_REMINDER",
)

SUPPORTED_LANGUAGES = ("en", "kn")

TEMPLATES: dict[str, dict[str, str]] = {
    "ELIGIBLE_NOT_APPLIED": {
        "en": "NMMS: {student_name} (SATS {sats_id}) is eligible. Please contact school to submit.",
        "kn": "NMMS: {student_name} (SATS {sats_id}) ಅರ್ಹರಾಗಿದ್ದಾರೆ. ಅರ್ಜಿ ಸಲ್ಲಿಸಲು ಶಾಲೆಯನ್ನು ಸಂಪರ್ಕಿಸಿ.",  # NEEDS NATIVE-SPEAKER REVIEW
    },
    "DOCUMENT_MISSING": {
        "en": "NMMS: Photo/signature or details missing for {student_name} (SATS {sats_id}). Submit at school.",
        "kn": "NMMS: {student_name} (SATS {sats_id}) ಅವರ ಫೋಟೋ/ಸಹಿ ಅಥವಾ ವಿವರಗಳು ಬಾಕಿ ಇವೆ. ಶಾಲೆಗೆ ನೀಡಿ.",  # NEEDS NATIVE-SPEAKER REVIEW
    },
    "SUBMITTED": {
        "en": "NMMS: Application submitted for {student_name} (SATS {sats_id}).",
        "kn": "NMMS: {student_name} (SATS {sats_id}) ಅವರ ಅರ್ಜಿ ಸಲ್ಲಿಸಲಾಗಿದೆ.",  # NEEDS NATIVE-SPEAKER REVIEW
    },
    "ADMIT_CARD_READY": {
        "en": "NMMS: Admit card ready for {student_name} (SATS {sats_id}). Collect from school.",
        "kn": "NMMS: {student_name} (SATS {sats_id}) ಅವರ ಪ್ರವೇಶ ಪತ್ರ ಸಿದ್ಧವಾಗಿದೆ. ಶಾಲೆಯಿಂದ ಪಡೆಯಿರಿ.",  # NEEDS NATIVE-SPEAKER REVIEW
    },
    "EXAM_REMINDER": {
        "en": "NMMS Reminder: Exam soon for {student_name} (SATS {sats_id}). Carry admit card & pen.",
        "kn": "NMMS ಜ್ಞಾಪನೆ: {student_name} (SATS {sats_id}) ಅವರಿಗೆ ಪರೀಕ್ಷೆ ಶೀಘ್ರದಲ್ಲಿದೆ. ಪ್ರವೇಶ ಪತ್ರ ತನ್ನಿ.",  # NEEDS NATIVE-SPEAKER REVIEW
    },
}


def _select_students_for_stage(stage: str, db_path: Path | None = None) -> list[dict]:
    """Return students matching the target SMS stage."""
    students = db.list_students(db_path=db_path)
    if stage == "ELIGIBLE_NOT_APPLIED":
        return [
            s
            for s in students
            if s.get("eligibility_result") == "READY"
            and s.get("status") != db.STATUS_SUBMITTED
        ]
    if stage == "DOCUMENT_MISSING":
        return [
            s
            for s in students
            if s.get("status") != db.STATUS_SUBMITTED
            and (
                s.get("eligibility_result") == "DETAILS_MISSING"
                or int(s.get("photo_ok") or 0) == 0
                or int(s.get("signature_ok") or 0) == 0
            )
        ]
    if stage in ("SUBMITTED", "ADMIT_CARD_READY", "EXAM_REMINDER"):
        return [s for s in students if s.get("status") == db.STATUS_SUBMITTED]
    return []


def generate_messages(stage: str, db_path: Path | None = None) -> int:
    """Generate simulated parent SMS notifications in English and Kannada.

    Supported stages:
        ``ELIGIBLE_NOT_APPLIED``, ``DOCUMENT_MISSING``, ``SUBMITTED``,
        ``ADMIT_CARD_READY``, ``EXAM_REMINDER``.
    Supported languages:
        ``en`` (English) and ``kn`` (Kannada).

    Reads:
        Student records via ``app.db.list_students()``.
    Writes:
        Appends simulated SMS entries to ``sms_log`` via ``app.db.add_sms``
        (never sends real SMS messages).
    Status set:
        Does not modify student status.

    Returns:
        int: Number of simulated messages written to ``sms_log``.
    """
    if stage not in VALID_STAGES:
        raise ValueError(
            f"Invalid SMS stage '{stage}'. Must be one of {', '.join(VALID_STAGES)}"
        )

    matched = _select_students_for_stage(stage, db_path=db_path)
    count = 0
    stage_templates = TEMPLATES[stage]

    for student in matched:
        sats_id = student["sats_id"]
        student_name = (student.get("student_name") or "Student").strip()
        for lang in SUPPORTED_LANGUAGES:
            msg = stage_templates[lang].format(
                student_name=student_name,
                sats_id=sats_id,
            )
            db.add_sms(
                sats_id=sats_id,
                language=lang,
                stage=stage,
                message=msg,
                db_path=db_path,
            )
            count += 1

    return count
