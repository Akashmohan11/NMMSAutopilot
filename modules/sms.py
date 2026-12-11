"""Simulated parent SMS generator module (stub — owned by teammate)."""

VALID_STAGES = (
    "ELIGIBLE_NOT_APPLIED",
    "DOCUMENT_MISSING",
    "SUBMITTED",
    "ADMIT_CARD_READY",
    "EXAM_REMINDER",
)

SUPPORTED_LANGUAGES = ("en", "kn")


def generate_messages(stage: str) -> int:
    """Generate simulated parent SMS notifications in English and Kannada.

    Supported stages:
        ``ELIGIBLE_NOT_APPLIED``, ``DOCUMENT_MISSING``, ``SUBMITTED``,
        ``ADMIT_CARD_READY``, ``EXAM_REMINDER``.
    Supported languages:
        ``en`` (English) and ``kn`` (Kannada).

    Reads:
        Student records via ``app.db.list_students()`` and ``app.db.students_by_status()``.
    Writes:
        Appends simulated SMS entries to ``sms_log`` via ``app.db.add_sms``
        (never sends real SMS messages).
    Status set:
        Does not modify student status.

    Returns:
        int: Number of simulated messages written to ``sms_log``.
    """
    raise NotImplementedError("Teammate will implement sms.generate_messages")
