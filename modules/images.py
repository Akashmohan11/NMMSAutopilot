"""Student photo and signature image processor module (stub — owned by teammate)."""


def process_student(sats_id: str) -> bool:
    """Resize and compress one student's photo and signature to portal JPEG limits.

    Reads:
        Student record via ``app.db.get_student(sats_id)``, image limits via
        ``app.config.load_settings()``, and source files in ``data/photos/``
        and ``data/signatures/``.
    Writes:
        Processed JPEGs in ``data/processed/`` and updates ``photo_ok`` and
        ``signature_ok`` (0 or 1) via ``app.db.update_student``.
        Calls ``app.db.refresh_ready(sats_id)`` after updating flags.
    Status set:
        Sets status to ``FILES_READY`` when both files pass before calling
        ``app.db.refresh_ready(sats_id)`` (which promotes to ``READY`` if
        ``eligibility_result == 'READY'``).

    Returns:
        bool: True if both photo and signature are valid and ready, else False.
    """
    raise NotImplementedError("Teammate will implement images.process_student")


def process_all() -> dict:
    """Process photos and signatures for all students in the database.

    Reads:
        Student records via ``app.db.list_students()`` and image settings via
        ``app.config.load_settings()``.
    Writes:
        Calls ``process_student(sats_id)`` for each student, updating
        ``photo_ok`` and ``signature_ok`` and calling ``app.db.refresh_ready``.
    Status set:
        Delegates to ``process_student`` (sets ``FILES_READY`` and lets
        ``app.db.refresh_ready`` promote to ``READY``).

    Returns:
        dict: Summary counts (e.g. ``{"processed": int, "ready": int, "failed": int}``).
    """
    raise NotImplementedError("Teammate will implement images.process_all")
