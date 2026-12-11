"""NMMS eligibility checker module (stub — owned by teammate)."""


def run_checks() -> dict:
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
    raise NotImplementedError("Teammate will implement eligibility.run_checks")
