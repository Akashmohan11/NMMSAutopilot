"""Dashboard routes and JSON API for NMMS Autopilot (port 5000)."""

from pathlib import Path
import re

from flask import (
    Blueprint,
    abort,
    current_app,
    jsonify,
    render_template,
    request,
    send_from_directory,
)

from app import config, db
from app.pipeline import get_pipeline_state
from modules.sms import VALID_STAGES

dashboard_bp = Blueprint("dashboard", __name__)


def _db_path() -> Path:
    return Path(current_app.config["DB_PATH"])


def _extract_seconds(detail: str | None) -> str:
    """Pull seconds=X.XX from a run_log detail string for display."""
    if not detail:
        return "-"
    match = re.search(r"seconds=([0-9]+\.[0-9]+)", detail)
    return f"{match.group(1)}s" if match else "-"


def _latest_review_reason(sats_id: str, db_path: Path) -> str:
    """Return the most recent NEEDS_REVIEW detail from run_log for a student."""
    logs = db.list_run_logs(sats_id=sats_id, db_path=db_path)
    for row in reversed(logs):
        if row["outcome"] == "NEEDS_REVIEW" and row["detail"]:
            return row["detail"]
    return ""


@dashboard_bp.route("/dashboard")
def dashboard_home():
    """Main headmaster dashboard with live summary cards, pipeline, and students table."""
    path = _db_path()
    status_filter = request.args.get("status", "").strip()
    eligibility_filter = request.args.get("eligibility", "").strip()

    counts = db.get_summary_counts(db_path=path)
    students = db.list_students(db_path=path)

    if status_filter:
        students = [s for s in students if s["status"] == status_filter]
    if eligibility_filter:
        students = [s for s in students if s.get("eligibility_result") == eligibility_filter]

    current_run = db.get_current_run_status(db_path=path)
    pipeline_state = get_pipeline_state()

    return render_template(
        "dashboard/index.html",
        counts=counts,
        students=students,
        status_filter=status_filter,
        eligibility_filter=eligibility_filter,
        valid_statuses=db.VALID_STATUSES,
        eligibility_options=("READY", "DETAILS_MISSING", "NOT_ELIGIBLE"),
        current_run=current_run,
        last_results=pipeline_state["last_results"],
        bot_process=pipeline_state["bot_process"],
        sms_stages=VALID_STAGES,
    )


@dashboard_bp.route("/api/summary")
def api_summary():
    """JSON endpoint polled every 2 seconds by /dashboard for live updates."""
    path = _db_path()
    pipeline_state = get_pipeline_state()
    return jsonify(
        {
            "counts": db.get_summary_counts(db_path=path),
            "current_run": db.get_current_run_status(db_path=path),
            "bot_process": pipeline_state["bot_process"],
            "last_results": pipeline_state["last_results"],
        }
    )


@dashboard_bp.route("/student/<sats_id>")
def student_detail(sats_id: str):
    """Detailed view for one student: fields, image thumbnails, run_log, sms_log."""
    path = _db_path()
    student = db.get_student(sats_id, db_path=path)
    if student is None:
        abort(404)

    run_logs = db.list_run_logs(sats_id=sats_id, db_path=path)
    sms_logs = db.list_sms(sats_id=sats_id, db_path=path)

    photo_name = (student.get("photo_file") or "").strip()
    sig_name = (student.get("signature_file") or "").strip()
    has_photo = bool(photo_name and (config.PROCESSED_DIR / Path(photo_name).name).is_file())
    has_sig = bool(sig_name and (config.PROCESSED_DIR / Path(sig_name).name).is_file())

    review_reason = student.get("eligibility_reason") or ""
    bot_reason = _latest_review_reason(sats_id, path)
    if student["status"] == db.STATUS_NEEDS_REVIEW and bot_reason:
        review_reason = bot_reason

    return render_template(
        "dashboard/student_detail.html",
        student=student,
        run_logs=run_logs,
        sms_logs=sms_logs,
        has_photo=has_photo,
        has_sig=has_sig,
        review_reason=review_reason,
    )


@dashboard_bp.route("/processed-file/<path:filename>")
def processed_file(filename: str):
    """Serve processed photo or signature thumbnails from data/processed/."""
    safe_name = Path(filename).name
    target = config.PROCESSED_DIR / safe_name
    if not target.is_file():
        abort(404)
    return send_from_directory(str(config.PROCESSED_DIR), safe_name)


@dashboard_bp.route("/needs-review")
def needs_review_list():
    """Headmaster to-do list: students with NEEDS_REVIEW or NOT_ELIGIBLE."""
    path = _db_path()
    items = []
    for student in db.list_students(db_path=path):
        is_needs_review = student["status"] == db.STATUS_NEEDS_REVIEW
        is_not_eligible = student.get("eligibility_result") == "NOT_ELIGIBLE"
        if not (is_needs_review or is_not_eligible):
            continue

        reason = student.get("eligibility_reason") or ""
        if is_needs_review:
            bot_reason = _latest_review_reason(student["sats_id"], path)
            if bot_reason:
                reason = bot_reason
        items.append({"student": student, "reason": reason or "Review required"})

    return render_template("dashboard/needs_review.html", items=items)


@dashboard_bp.route("/import-errors")
def import_errors_list():
    """Display CSV rows rejected at intake with reasons."""
    errors = db.list_import_errors(db_path=_db_path())
    return render_template("dashboard/import_errors.html", errors=errors)


@dashboard_bp.route("/runs")
def runs_list():
    """List past and active bot runs with outcome counts."""
    runs = db.list_runs(db_path=_db_path())
    return render_template("dashboard/runs.html", runs=runs)


@dashboard_bp.route("/runs/<run_id>")
def run_detail(run_id: str):
    """Step-by-step log for one run_id including seconds per student."""
    logs = db.list_run_logs(run_id=run_id, db_path=_db_path())
    if not logs:
        abort(404)

    enriched = []
    for row in logs:
        entry = dict(row)
        entry["seconds"] = _extract_seconds(row.get("detail"))
        enriched.append(entry)

    return render_template("dashboard/run_detail.html", run_id=run_id, logs=enriched)


@dashboard_bp.route("/sms")
def sms_view():
    """Phone-style chat-bubble view of simulated SMS notifications."""
    path = _db_path()
    lang = request.args.get("lang", "en").strip().lower()
    if lang not in ("en", "kn"):
        lang = "en"

    students_by_id = {
        s["sats_id"]: s for s in db.list_students(db_path=path)
    }
    all_sms = db.list_sms(db_path=path)
    enriched = []
    for row in all_sms:
        entry = dict(row)
        stu = students_by_id.get(entry["sats_id"], {})
        entry["student_name"] = stu.get("student_name") or entry["sats_id"]
        entry["mobile"] = stu.get("mobile") or "-"
        enriched.append(entry)

    return render_template(
        "dashboard/sms.html",
        messages=enriched,
        selected_lang=lang,
    )
