"""Class list CSV import module (stub — owned by teammate)."""

from pathlib import Path


def import_class_list(csv_path: Path | str) -> dict:
    """Import a Class 8 student CSV into the students table.

    Reads:
        The CSV file at ``csv_path`` (columns defined in SPEC.md).
    Writes:
        Valid rows into ``students`` via ``app.db.upsert_student``,
        and invalid rows into ``import_errors`` via ``app.db.add_import_error``.
        Calls ``app.db.refresh_ready(sats_id)`` after importing each student.
    Status set:
        Sets student status to ``IMPORTED`` for each newly imported row.

    Returns:
        dict: ``{"imported": int, "errors": int}``
    """
    raise NotImplementedError("Teammate will implement intake.import_class_list")
