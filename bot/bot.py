"""Playwright form-filling bot for the Mock KSEAB NMMS Portal.

Safety rules enforced here:
- Only connects to localhost / 127.0.0.1.
- Never reads, stores, types, or guesses passwords or OTPs.
- Never uses persistent browser profiles or saved cookies/storage state.
- Reads and writes student state exclusively via app/db.py.
"""

import argparse
from datetime import datetime, timezone
from pathlib import Path
import time
from urllib.parse import urlparse

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from app import config, db
from bot.field_map import FIELD_MAP, resolve_field_value

SELECTOR_TIMEOUT_MS = 10_000
LOGIN_WAIT_TIMEOUT_MS = 300_000  # 5 minutes for human login + OTP
SCREENSHOTS_DIR = config.DATA_DIR / "bot_screenshots"
SATS_COMPARE_FIELDS = (
    "student_name",
    "gender",
    "dob",
    "category",
    "parent_name",
)


def _validate_mock_portal_url(base_url: str) -> str:
    """Refuse to run unless base_url points to localhost or 127.0.0.1."""
    clean_url = str(base_url).strip().rstrip("/")
    parsed = urlparse(clean_url)
    if parsed.scheme not in ("http", "https") or parsed.hostname not in (
        "localhost",
        "127.0.0.1",
    ):
        raise ValueError(
            f"Refusing to run bot against non-local URL: {base_url!r}. "
            "Only localhost or 127.0.0.1 mock portal is allowed."
        )
    return clean_url


def _save_failure_screenshot(page, run_id: str, sats_id: str) -> str | None:
    """Save a screenshot of the form page on failure (never login or OTP pages)."""
    try:
        current_url = (page.url or "").lower()
        if "/login" in current_url or "/otp" in current_url:
            return None
        SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
        shot_path = SCREENSHOTS_DIR / f"{run_id}_{sats_id}.png"
        page.screenshot(path=str(shot_path), full_page=True)
        return str(shot_path)
    except Exception:
        return None


def _compare_sats_fields(page, student: dict) -> list[str]:
    """Compare read-only SATS fields on screen (Sl. No. 7-11) against students table."""
    mismatches = []
    for field_name in SATS_COMPARE_FIELDS:
        expected = str(student.get(field_name) or "").strip()
        found = page.input_value(f"#sats_{field_name}", timeout=SELECTOR_TIMEOUT_MS).strip()
        if expected != found:
            mismatches.append(
                f"{field_name}: expected '{expected}', found '{found}'"
            )
    return mismatches


def _fill_and_submit_student(
    page,
    base_url: str,
    student: dict,
    bot_defaults: dict,
    dry_run: bool,
) -> tuple[str, str]:
    """Execute steps 1-6 on the portal for one student.

    Returns:
        (outcome, detail_message) where outcome is one of:
        'SUBMITTED', 'DRY_RUN_OK', or 'NEEDS_REVIEW'.
    """
    sats_id = str(student["sats_id"]).strip()

    # Step 1: Enter SATS ID and click VIEW
    page.goto(f"{base_url}/apply", timeout=SELECTOR_TIMEOUT_MS)
    page.wait_for_selector("#sats_id", timeout=SELECTOR_TIMEOUT_MS)
    page.fill("#sats_id", sats_id, timeout=SELECTOR_TIMEOUT_MS)
    page.click("#view_sats_btn", timeout=SELECTOR_TIMEOUT_MS)

    page.wait_for_selector("#sats_student_name, .error-box", timeout=SELECTOR_TIMEOUT_MS)
    if page.locator(".error-box").count() > 0 and page.locator("#sats_student_name").count() == 0:
        portal_err = page.locator(".error-box").first.inner_text().strip()
        return "NEEDS_REVIEW", f"SATS lookup rejected by portal: {portal_err}"

    # Step 2: Verify read-only SATS fields match class list
    mismatches = _compare_sats_fields(page, student)
    if mismatches:
        return "NEEDS_REVIEW", "SATS mismatch — " + "; ".join(mismatches)

    # Step 3: Fill school authority fields (Sl. No. 12 to 31)
    for mapping in FIELD_MAP:
        selector = f"#{mapping['portal_field']}"
        value = resolve_field_value(mapping, student, bot_defaults)
        if mapping["input_type"] == "select":
            page.select_option(selector, value=value, timeout=SELECTOR_TIMEOUT_MS)
        else:
            page.fill(selector, value, timeout=SELECTOR_TIMEOUT_MS)

    # Step 4: Upload processed photo and signature from data/processed/
    photo_name = str(student.get("photo_file") or "").strip()
    sig_name = str(student.get("signature_file") or "").strip()
    photo_path = config.PROCESSED_DIR / photo_name
    sig_path = config.PROCESSED_DIR / sig_name

    if not photo_name or not photo_path.is_file():
        return "NEEDS_REVIEW", f"Processed photo missing: {photo_path}"
    if not sig_name or not sig_path.is_file():
        return "NEEDS_REVIEW", f"Processed signature missing: {sig_path}"

    page.set_input_files("#photo", str(photo_path), timeout=SELECTOR_TIMEOUT_MS)
    page.set_input_files("#signature", str(sig_path), timeout=SELECTOR_TIMEOUT_MS)

    # Step 5: Tick HM declaration
    page.check("#declaration", timeout=SELECTOR_TIMEOUT_MS)

    if dry_run:
        return "DRY_RUN_OK", "Dry run filled form and skipped final submit"

    # Step 6: Submit and check portal response
    page.click("#submit_application", timeout=SELECTOR_TIMEOUT_MS)
    page.wait_for_selector("#submission_status, .error-box", timeout=SELECTOR_TIMEOUT_MS)

    if page.locator(".error-box").count() > 0:
        portal_err = " ".join(page.locator(".error-box").first.inner_text().split())
        return "NEEDS_REVIEW", f"Portal rejected submission: {portal_err}"

    status_text = page.locator("#submission_status").first.inner_text().strip()
    if "submitted" not in status_text.lower():
        return "NEEDS_REVIEW", f"Unexpected confirmation message: {status_text}"

    return "SUBMITTED", status_text


def _process_one_student(
    page,
    base_url: str,
    student: dict,
    bot_defaults: dict,
    dry_run: bool,
    run_id: str,
    db_path: Path | None,
) -> str:
    """Process one READY student with 1 retry on Playwright timeout.

    Returns summary bucket key: 'submitted', 'needs_review', or 'dry_run_ok'.
    """
    sats_id = str(student["sats_id"]).strip()
    start_time = time.monotonic()

    for attempt in (1, 2):
        try:
            outcome, detail = _fill_and_submit_student(
                page=page,
                base_url=base_url,
                student=student,
                bot_defaults=bot_defaults,
                dry_run=dry_run,
            )
            elapsed = time.monotonic() - start_time

            if outcome == "DRY_RUN_OK":
                db.add_run_log(
                    run_id=run_id,
                    sats_id=sats_id,
                    step="submit",
                    outcome="DRY_RUN_OK",
                    detail=f"seconds={elapsed:.2f}; {detail}",
                    db_path=db_path,
                )
                return "dry_run_ok"

            if outcome == "SUBMITTED":
                log_outcome = "FIRST_TRY_OK" if attempt == 1 else "RETRY_OK"
                db.update_student(
                    sats_id,
                    db_path=db_path,
                    status=db.STATUS_SUBMITTED,
                )
                db.add_run_log(
                    run_id=run_id,
                    sats_id=sats_id,
                    step="submit",
                    outcome=log_outcome,
                    detail=f"seconds={elapsed:.2f}; {detail}",
                    db_path=db_path,
                )
                return "submitted"

            # Portal error, SATS mismatch, or missing processed file -> NEEDS_REVIEW (no blind retry)
            shot = _save_failure_screenshot(page, run_id, sats_id)
            shot_note = f" screenshot={shot}" if shot else ""
            db.update_student(
                sats_id,
                db_path=db_path,
                status=db.STATUS_NEEDS_REVIEW,
            )
            db.add_run_log(
                run_id=run_id,
                sats_id=sats_id,
                step="verify_or_submit",
                outcome="NEEDS_REVIEW",
                detail=f"seconds={elapsed:.2f}; {detail}{shot_note}",
                db_path=db_path,
            )
            return "needs_review"

        except PlaywrightTimeoutError as exc:
            if attempt == 1:
                db.add_run_log(
                    run_id=run_id,
                    sats_id=sats_id,
                    step="attempt_1",
                    outcome="TIMEOUT_RETRY",
                    detail=f"Retrying after timeout: {exc}",
                    db_path=db_path,
                )
                continue

            elapsed = time.monotonic() - start_time
            shot = _save_failure_screenshot(page, run_id, sats_id)
            shot_note = f" screenshot={shot}" if shot else ""
            db.update_student(
                sats_id,
                db_path=db_path,
                status=db.STATUS_NEEDS_REVIEW,
            )
            db.add_run_log(
                run_id=run_id,
                sats_id=sats_id,
                step="attempt_2",
                outcome="NEEDS_REVIEW",
                detail=f"seconds={elapsed:.2f}; Timed out twice: {exc}{shot_note}",
                db_path=db_path,
            )
            return "needs_review"

        except Exception as exc:
            elapsed = time.monotonic() - start_time
            shot = _save_failure_screenshot(page, run_id, sats_id)
            shot_note = f" screenshot={shot}" if shot else ""
            db.update_student(
                sats_id,
                db_path=db_path,
                status=db.STATUS_NEEDS_REVIEW,
            )
            db.add_run_log(
                run_id=run_id,
                sats_id=sats_id,
                step="error",
                outcome="NEEDS_REVIEW",
                detail=f"seconds={elapsed:.2f}; Unexpected error: {exc}{shot_note}",
                db_path=db_path,
            )
            return "needs_review"

    return "needs_review"


def _run_students_on_page(
    page,
    base_url: str,
    bot_defaults: dict,
    dry_run: bool,
    limit: int | None,
    run_id: str,
    db_path: Path | None,
) -> dict:
    """Loop through students in autopilot.db and process READY rows."""
    summary = {
        "submitted": 0,
        "needs_review": 0,
        "skipped": 0,
        "dry_run_ok": 0,
    }

    ready_processed = 0
    for student in db.list_students(db_path=db_path):
        sats_id = str(student["sats_id"])
        status = student["status"]

        if status == db.STATUS_SUBMITTED:
            summary["skipped"] += 1
            db.add_run_log(
                run_id=run_id,
                sats_id=sats_id,
                step="check_status",
                outcome="SKIPPED_ALREADY_SUBMITTED",
                detail="seconds=0.00; Already SUBMITTED",
                db_path=db_path,
            )
            continue

        if status != db.STATUS_READY:
            continue

        if limit is not None and ready_processed >= limit:
            break

        ready_processed += 1
        bucket = _process_one_student(
            page=page,
            base_url=base_url,
            student=student,
            bot_defaults=bot_defaults,
            dry_run=dry_run,
            run_id=run_id,
            db_path=db_path,
        )
        summary[bucket] += 1

    return summary


def run_bot(
    dry_run: bool = False,
    page=None,
    limit: int | None = None,
    headless: bool = False,
    db_path: Path | None = None,
) -> dict:
    """Fill and submit READY student applications on the mock KSEAB portal.

    Reads:
        Students via ``app.db.list_students()``, portal ``base_url`` and
        ``bot_defaults`` via ``app.config.load_settings()``, and processed
        image files in ``data/processed/``.
    Writes:
        Per-student run steps via ``app.db.add_run_log`` and student status via
        ``app.db.update_student``. Saves failure screenshots (never login/OTP)
        to ``data/bot_screenshots/``.
    Status set:
        Sets status to ``SUBMITTED`` on accepted submission, or
        ``NEEDS_REVIEW`` on SATS mismatch, portal rejection, or timeout.
        When ``dry_run=True``, logs ``DRY_RUN_OK`` and leaves status unchanged.

    Returns:
        dict: ``{"submitted": int, "needs_review": int, "skipped": int, "dry_run_ok": int}``
    """
    settings = config.load_settings()
    base_url = _validate_mock_portal_url(settings["portal"]["base_url"])
    bot_defaults = settings.get("bot_defaults", {})
    run_id = datetime.now(timezone.utc).strftime("run_%Y%m%d_%H%M%S")

    if page is not None:
        return _run_students_on_page(
            page=page,
            base_url=base_url,
            bot_defaults=bot_defaults,
            dry_run=dry_run,
            limit=limit,
            run_id=run_id,
            db_path=db_path,
        )

    summary = {
        "submitted": 0,
        "needs_review": 0,
        "skipped": 0,
        "dry_run_ok": 0,
    }

    with sync_playwright() as p:
        # Ephemeral browser context: no persistent profile, no saved cookies/storage
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context()
        active_page = context.new_page()
        try:
            active_page.goto(f"{base_url}/login", timeout=SELECTOR_TIMEOUT_MS)
            print("Log in and enter the OTP in the browser window. The bot will continue after you do.")
            try:
                active_page.wait_for_selector(
                    "#open_nmms_form, #sats_id",
                    timeout=LOGIN_WAIT_TIMEOUT_MS,
                )
            except PlaywrightTimeoutError:
                print(
                    "Timed out after 5 minutes waiting for human login and OTP. "
                    "Stopping cleanly."
                )
                return summary

            summary = _run_students_on_page(
                page=active_page,
                base_url=base_url,
                bot_defaults=bot_defaults,
                dry_run=dry_run,
                limit=limit,
                run_id=run_id,
                db_path=db_path,
            )
        finally:
            context.close()
            browser.close()

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the NMMS Autopilot form-fill bot against the local Mock Portal."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fill forms without clicking final Submit.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of READY students to process.",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run Chromium headless (note: human login requires a visible window unless testing).",
    )
    args = parser.parse_args()

    result = run_bot(
        dry_run=args.dry_run,
        limit=args.limit,
        headless=args.headless,
    )
    print(
        "Bot run finished: "
        f"submitted={result['submitted']}, "
        f"needs_review={result['needs_review']}, "
        f"skipped={result['skipped']}, "
        f"dry_run_ok={result['dry_run_ok']}"
    )


if __name__ == "__main__":
    main()
