"""Playwright form-filling bot for the Mock KSEAB NMMS Portal.

Supports two modes:
- page (default): fills the current page, highlights filled fields, shows a
  banner, and waits for the headmaster to click Next/Submit.
- auto: fills every page and clicks Next and Submit automatically.

Safety rules enforced here:
- Only connects to localhost / 127.0.0.1.
- Never reads, stores, types, or guesses passwords or OTPs.
- Never uses persistent browser profiles or saved cookies/storage state.
- Reads and writes student state exclusively via app/db.py.
"""

import argparse
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
import time
from urllib.parse import urlparse

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from app import config, db
from bot.field_map import FIELD_MAP, resolve_field_value

SELECTOR_TIMEOUT_MS = 10_000
LOGIN_WAIT_TIMEOUT_MS = 300_000   # 5 minutes for human login + OTP
PAGE_MODE_WAIT_TIMEOUT_MS = 600_000  # 10 minutes per page for headmaster review
SCREENSHOTS_DIR = config.DATA_DIR / "bot_screenshots"
VALID_MODES = ("auto", "page")
SATS_COMPARE_FIELDS = (
    "student_name",
    "gender",
    "dob",
    "category",
    "parent_name",
)


class _PrintValueParser(HTMLParser):
    """Extract <td id='print_val_<field>'> text values from print_view HTML."""

    def __init__(self) -> None:
        super().__init__()
        self.values: dict[str, str] = {}
        self._current_field: str | None = None
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "td":
            attr_map = dict(attrs)
            elem_id = attr_map.get("id") or ""
            if elem_id.startswith("print_val_"):
                self._current_field = elem_id[len("print_val_"):]
                self._chunks = []

    def handle_data(self, data: str) -> None:
        if self._current_field is not None:
            self._chunks.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "td" and self._current_field is not None:
            self.values[self._current_field] = "".join(self._chunks).strip()
            self._current_field = None
            self._chunks = []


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


def _scroll_and_highlight(
    page,
    selector: str,
    highlight_ms: int,
    keep_highlight: bool = False,
) -> None:
    """Scroll an element smoothly into view and apply a visible highlight outline."""
    page.evaluate(
        """({ sel, ms, keep }) => {
            const el = document.querySelector(sel);
            if (!el) return;
            el.scrollIntoView({ behavior: 'smooth', block: 'center' });
            el.style.outline = '3px solid #f59e0b';
            el.style.outlineOffset = '2px';
            el.style.backgroundColor = '#fef9c3';
            if (!keep) {
                setTimeout(() => {
                    el.style.outline = '';
                    el.style.outlineOffset = '';
                    el.style.backgroundColor = '';
                }, ms > 0 ? ms : 0);
            }
        }""",
        {"sel": selector, "ms": highlight_ms, "keep": keep_highlight},
    )


def _pause_briefly(page, ms: int) -> None:
    """Brief visible pause between steps/pages when slowing is enabled."""
    if ms > 0:
        page.wait_for_timeout(ms)


def _inject_page_banner(page, message: str) -> None:
    """Show a non-intrusive instruction banner at the top of the current portal page."""
    page.evaluate(
        """(msg) => {
            let banner = document.getElementById('nmms_bot_banner');
            if (!banner) {
                banner = document.createElement('div');
                banner.id = 'nmms_bot_banner';
                banner.style.cssText = [
                    'position: sticky',
                    'top: 0',
                    'z-index: 9999',
                    'background: #1d4ed8',
                    'color: #ffffff',
                    'padding: 12px 18px',
                    'font-family: Arial, sans-serif',
                    'font-size: 15px',
                    'font-weight: 700',
                    'border-bottom: 3px solid #f59e0b',
                    'box-shadow: 0 2px 6px rgba(0,0,0,0.2)',
                ].join(';');
                document.body.prepend(banner);
            }
            banner.textContent = msg;
        }""",
        message,
    )


def _inject_end_overlay(page, summary: dict) -> None:
    """Display an end-of-run summary overlay telling the user to press Enter."""
    page.evaluate(
        """(s) => {
            const existing = document.getElementById('nmms_bot_summary_overlay');
            if (existing) existing.remove();
            const box = document.createElement('div');
            box.id = 'nmms_bot_summary_overlay';
            box.style.cssText = [
                'position: fixed',
                'top: 20px',
                'right: 20px',
                'z-index: 10000',
                'background: #0f294a',
                'color: #ffffff',
                'padding: 18px 22px',
                'border-radius: 6px',
                'border: 3px solid #f59e0b',
                'font-family: Arial, sans-serif',
                'max-width: 380px',
                'box-shadow: 0 8px 24px rgba(0,0,0,0.35)',
            ].join(';');
            box.innerHTML = `
                <div style="font-size:16px;font-weight:700;margin-bottom:8px;">
                    NMMS Autopilot Run Complete
                </div>
                <div style="font-size:14px;line-height:1.6;">
                    Submitted: <strong>${s.submitted}</strong><br>
                    Needs review: <strong>${s.needs_review}</strong><br>
                    Skipped: <strong>${s.skipped}</strong><br>
                    Dry run OK: <strong>${s.dry_run_ok}</strong>
                </div>
                <div style="margin-top:10px;padding-top:8px;border-top:1px solid #475569;color:#fde68a;font-weight:700;font-size:13px;">
                    Press Enter in the terminal to close
                </div>
            `;
            document.body.appendChild(box);
        }""",
        summary,
    )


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


def _log_headmaster_edits(
    page,
    base_url: str,
    run_id: str,
    sats_id: str,
    filled_snapshot: dict[str, str],
    db_path: Path | None,
) -> None:
    """Compare submitted print-view values with what the bot filled and log any edits."""
    try:
        href = page.locator("#print_link").first.get_attribute("href", timeout=SELECTOR_TIMEOUT_MS)
        if not href:
            return
        resp = page.request.get(f"{base_url}{href}")
        if not resp.ok:
            return
        parser = _PrintValueParser()
        parser.feed(resp.text())
        for field_name, old_val in filled_snapshot.items():
            if field_name not in parser.values:
                continue
            new_val = parser.values[field_name]
            if str(old_val).strip() != str(new_val).strip():
                db.add_run_log(
                    run_id=run_id,
                    sats_id=sats_id,
                    step="headmaster_edit",
                    outcome="HEADMASTER_EDITED",
                    detail=f"field={field_name}, old='{old_val}', new='{new_val}'",
                    db_path=db_path,
                )
    except Exception:
        # Never fail a completed submission just because edit-diff inspection failed
        return


def _fill_and_submit_student(
    page,
    base_url: str,
    student: dict,
    bot_defaults: dict,
    dry_run: bool,
    mode: str,
    highlight_ms: int,
    run_id: str,
    db_path: Path | None,
) -> tuple[str, str]:
    """Execute the portal workflow for one student in 'auto' or 'page' mode."""
    sats_id = str(student["sats_id"]).strip()
    keep_highlight = mode == "page"

    # Page 1: SATS lookup (/apply)
    db.add_run_log(
        run_id=run_id,
        sats_id=sats_id,
        step="student_start",
        outcome="RUNNING",
        detail=f"student={sats_id}; page=/apply; status=filling",
        db_path=db_path,
    )
    page.goto(f"{base_url}/apply", timeout=SELECTOR_TIMEOUT_MS)
    page.wait_for_selector("#sats_id", timeout=SELECTOR_TIMEOUT_MS)
    _scroll_and_highlight(page, "#sats_id", highlight_ms, keep_highlight=keep_highlight)
    page.fill("#sats_id", sats_id, timeout=SELECTOR_TIMEOUT_MS)

    if mode == "page":
        _scroll_and_highlight(page, "#view_sats_btn", highlight_ms, keep_highlight=True)
        _inject_page_banner(
            page,
            "Bot has filled this page. Check the details, change anything that is wrong, "
            "then click Next yourself (click VIEW).",
        )
        db.add_run_log(
            run_id=run_id,
            sats_id=sats_id,
            step="wait_headmaster",
            outcome="WAITING_FOR_HEADMASTER",
            detail=f"student={sats_id}; page=/apply; waiting for headmaster",
            db_path=db_path,
        )
        try:
            page.wait_for_selector(
                "#sats_student_name, .error-box",
                timeout=PAGE_MODE_WAIT_TIMEOUT_MS,
            )
        except PlaywrightTimeoutError:
            return (
                "NEEDS_REVIEW",
                "Timed out after 10 minutes waiting for headmaster on /apply",
            )
    else:
        _pause_briefly(page, highlight_ms)
        page.click("#view_sats_btn", timeout=SELECTOR_TIMEOUT_MS)
        page.wait_for_selector("#sats_student_name, .error-box", timeout=SELECTOR_TIMEOUT_MS)

    if page.locator(".error-box").count() > 0 and page.locator("#sats_student_name").count() == 0:
        portal_err = page.locator(".error-box").first.inner_text().strip()
        return "NEEDS_REVIEW", f"SATS lookup rejected by portal: {portal_err}"

    # Detect if headmaster changed SATS ID on /apply in page mode
    fetched_sats_id = page.input_value("#sats_sats_id", timeout=SELECTOR_TIMEOUT_MS).strip()
    if mode == "page" and fetched_sats_id and fetched_sats_id != sats_id:
        db.add_run_log(
            run_id=run_id,
            sats_id=sats_id,
            step="headmaster_edit",
            outcome="HEADMASTER_EDITED",
            detail=f"field=sats_id, old='{sats_id}', new='{fetched_sats_id}'",
            db_path=db_path,
        )

    db.add_run_log(
        run_id=run_id,
        sats_id=sats_id,
        step="form_page",
        outcome="RUNNING",
        detail=f"student={sats_id}; page=/apply/form/{fetched_sats_id or sats_id}; status=filling",
        db_path=db_path,
    )

    # Verify read-only SATS fields match class list
    mismatches = _compare_sats_fields(page, student)
    if mismatches:
        return "NEEDS_REVIEW", "SATS mismatch — " + "; ".join(mismatches)

    # Page 2: Fill school authority fields (Sl. No. 12 to 31) one by one
    filled_snapshot: dict[str, str] = {}
    for mapping in FIELD_MAP:
        field_name = mapping["portal_field"]
        selector = f"#{field_name}"
        value = resolve_field_value(mapping, student, bot_defaults)
        _scroll_and_highlight(page, selector, highlight_ms, keep_highlight=keep_highlight)
        if mapping["input_type"] == "select":
            page.select_option(selector, value=value, timeout=SELECTOR_TIMEOUT_MS)
        else:
            page.fill(selector, value, timeout=SELECTOR_TIMEOUT_MS)
        filled_snapshot[field_name] = value

    # Upload processed photo and signature from data/processed/
    photo_name = str(student.get("photo_file") or "").strip()
    sig_name = str(student.get("signature_file") or "").strip()
    photo_path = config.PROCESSED_DIR / photo_name
    sig_path = config.PROCESSED_DIR / sig_name

    if not photo_name or not photo_path.is_file():
        return "NEEDS_REVIEW", f"Processed photo missing: {photo_path}"
    if not sig_name or not sig_path.is_file():
        return "NEEDS_REVIEW", f"Processed signature missing: {sig_path}"

    _scroll_and_highlight(page, "#photo", highlight_ms, keep_highlight=keep_highlight)
    page.set_input_files("#photo", str(photo_path), timeout=SELECTOR_TIMEOUT_MS)

    _scroll_and_highlight(page, "#signature", highlight_ms, keep_highlight=keep_highlight)
    page.set_input_files("#signature", str(sig_path), timeout=SELECTOR_TIMEOUT_MS)

    # Tick HM declaration
    _scroll_and_highlight(page, "#declaration", highlight_ms, keep_highlight=keep_highlight)
    page.check("#declaration", timeout=SELECTOR_TIMEOUT_MS)

    if dry_run:
        if mode == "page":
            _inject_page_banner(
                page,
                "Dry run complete: Bot has filled this page without submitting.",
            )
        return "DRY_RUN_OK", "Dry run filled form and skipped final submit"

    if mode == "page":
        _scroll_and_highlight(page, "#submit_application", highlight_ms, keep_highlight=True)
        _inject_page_banner(
            page,
            "Bot has filled this page. Check the details, change anything that is wrong, "
            "then click Next yourself (click Submit).",
        )
        db.add_run_log(
            run_id=run_id,
            sats_id=sats_id,
            step="wait_headmaster",
            outcome="WAITING_FOR_HEADMASTER",
            detail=f"student={sats_id}; page=/apply/form/{fetched_sats_id or sats_id}; waiting for headmaster",
            db_path=db_path,
        )
        try:
            page.wait_for_selector(
                "#submission_status, .error-box",
                timeout=PAGE_MODE_WAIT_TIMEOUT_MS,
            )
        except PlaywrightTimeoutError:
            return (
                "NEEDS_REVIEW",
                "Timed out after 10 minutes waiting for headmaster on /apply/form",
            )
    else:
        _pause_briefly(page, highlight_ms)
        page.click("#submit_application", timeout=SELECTOR_TIMEOUT_MS)
        page.wait_for_selector("#submission_status, .error-box", timeout=SELECTOR_TIMEOUT_MS)

    if page.locator(".error-box").count() > 0:
        portal_err = " ".join(page.locator(".error-box").first.inner_text().split())
        return "NEEDS_REVIEW", f"Portal rejected submission: {portal_err}"

    status_text = page.locator("#submission_status").first.inner_text().strip()
    if "submitted" not in status_text.lower():
        return "NEEDS_REVIEW", f"Unexpected confirmation message: {status_text}"

    if mode == "page":
        _log_headmaster_edits(
            page=page,
            base_url=base_url,
            run_id=run_id,
            sats_id=sats_id,
            filled_snapshot=filled_snapshot,
            db_path=db_path,
        )

    return "SUBMITTED", status_text


def _process_one_student(
    page,
    base_url: str,
    student: dict,
    bot_defaults: dict,
    dry_run: bool,
    mode: str,
    highlight_ms: int,
    run_id: str,
    db_path: Path | None,
) -> str:
    """Process one READY student; in auto mode retry once on Playwright timeout."""
    sats_id = str(student["sats_id"]).strip()
    start_time = time.monotonic()
    max_attempts = 2 if mode == "auto" else 1

    for attempt in range(1, max_attempts + 1):
        try:
            outcome, detail = _fill_and_submit_student(
                page=page,
                base_url=base_url,
                student=student,
                bot_defaults=bot_defaults,
                dry_run=dry_run,
                mode=mode,
                highlight_ms=highlight_ms,
                run_id=run_id,
                db_path=db_path,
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
            if attempt < max_attempts:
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
                detail=f"seconds={elapsed:.2f}; Timed out: {exc}{shot_note}",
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
    mode: str,
    highlight_ms: int,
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
            mode=mode,
            highlight_ms=highlight_ms,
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
    mode: str = "page",
    fast: bool = False,
) -> dict:
    """Fill and submit READY student applications on the mock KSEAB portal.

    Parameters:
        dry_run: Fill forms without final Submit and log DRY_RUN_OK.
        page: Optional already-logged-in Playwright Page (used by tests).
        limit: Optional maximum number of READY students to process.
        headless: Run Chromium headless (default False).
        db_path: Optional SQLite path override for testing.
        mode: ``"page"`` (default, waits for headmaster Next/Submit) or ``"auto"``.
        fast: Disable slow_mo and highlight pauses (for automated tests).

    Returns:
        dict: ``{"submitted": int, "needs_review": int, "skipped": int, "dry_run_ok": int}``
    """
    if mode not in VALID_MODES:
        raise ValueError(f"Invalid bot mode {mode!r}; expected one of {VALID_MODES}")

    settings = config.load_settings()
    base_url = _validate_mock_portal_url(settings["portal"]["base_url"])
    bot_defaults = settings.get("bot_defaults", {})
    bot_cfg = settings.get("bot", {})
    slow_mo_ms = 0 if fast else int(bot_cfg.get("slow_mo_ms", 400))
    highlight_ms = 0 if fast else int(bot_cfg.get("highlight_ms", 900))

    run_id = datetime.now(timezone.utc).strftime("run_%Y%m%d_%H%M%S_%f")
    db.add_run_log(
        run_id=run_id,
        sats_id=None,
        step="run_start",
        outcome="RUNNING",
        detail=f"mode={mode}; dry_run={dry_run}",
        db_path=db_path,
    )

    if page is not None:
        summary = _run_students_on_page(
            page=page,
            base_url=base_url,
            bot_defaults=bot_defaults,
            dry_run=dry_run,
            mode=mode,
            highlight_ms=highlight_ms,
            limit=limit,
            run_id=run_id,
            db_path=db_path,
        )
        db.add_run_log(
            run_id=run_id,
            sats_id=None,
            step="run_end",
            outcome="DONE",
            detail=(
                f"submitted={summary['submitted']}, needs_review={summary['needs_review']}, "
                f"skipped={summary['skipped']}, dry_run_ok={summary['dry_run_ok']}"
            ),
            db_path=db_path,
        )
        return summary

    summary = {
        "submitted": 0,
        "needs_review": 0,
        "skipped": 0,
        "dry_run_ok": 0,
    }

    with sync_playwright() as p:
        # Ephemeral browser context: no persistent profile, no saved cookies/storage
        browser = p.chromium.launch(headless=headless, slow_mo=slow_mo_ms)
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
                db.add_run_log(
                    run_id=run_id,
                    sats_id=None,
                    step="run_end",
                    outcome="DONE",
                    detail="login_timeout",
                    db_path=db_path,
                )
                return summary

            summary = _run_students_on_page(
                page=active_page,
                base_url=base_url,
                bot_defaults=bot_defaults,
                dry_run=dry_run,
                mode=mode,
                highlight_ms=highlight_ms,
                limit=limit,
                run_id=run_id,
                db_path=db_path,
            )
            db.add_run_log(
                run_id=run_id,
                sats_id=None,
                step="run_end",
                outcome="DONE",
                detail=(
                    f"submitted={summary['submitted']}, needs_review={summary['needs_review']}, "
                    f"skipped={summary['skipped']}, dry_run_ok={summary['dry_run_ok']}"
                ),
                db_path=db_path,
            )

            if not headless:
                _inject_end_overlay(active_page, summary)
                print(
                    "Run complete. Browser kept open for inspection. "
                    "Press Enter in the terminal to close..."
                )
                try:
                    input()
                except EOFError:
                    pass
        finally:
            context.close()
            browser.close()

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the NMMS Autopilot form-fill bot against the local Mock Portal."
    )
    parser.add_argument(
        "--mode",
        choices=VALID_MODES,
        default="page",
        help="Bot mode: 'page' (default, waits for headmaster Next/Submit) or 'auto'.",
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
    parser.add_argument(
        "--fast",
        action="store_true",
        help="Disable slow_mo and highlight pauses (for automated tests).",
    )
    args = parser.parse_args()

    result = run_bot(
        dry_run=args.dry_run,
        limit=args.limit,
        headless=args.headless,
        mode=args.mode,
        fast=args.fast,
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
