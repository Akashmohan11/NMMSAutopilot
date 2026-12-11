"""Playwright form-filling bot (stub — will be implemented next)."""


def run_bot(dry_run: bool = False) -> dict:
    """Fill and submit READY student applications on the mock KSEAB portal.

    Note:
        The human headmaster must type the OTP manually on the portal login flow.
        The bot must NEVER read or auto-fill the demo OTP from settings.yaml.

    Reads:
        Students with status ``READY`` via ``app.db.students_by_status('READY')``,
        portal URL/credentials via ``app.config.load_settings()``, and processed
        image files in ``data/processed/``.
    Writes:
        Appends per-student step logs via ``app.db.add_run_log`` and updates
        student status via ``app.db.update_student``.
    Status set:
        Sets status to ``SUBMITTED`` on accepted submission, or
        ``NEEDS_REVIEW`` if SATS data mismatches or portal validation fails.

    Returns:
        dict: Summary counts (e.g. ``{"submitted": int, "needs_review": int, "dry_run": bool}``).
    """
    raise NotImplementedError("Bot will be implemented in the next phase")
