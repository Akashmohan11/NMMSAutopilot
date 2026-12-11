"""Pipeline action routes connecting the dashboard to teammate modules and bot.py.

Every module is called strictly through its public contract in SPEC.md.
Stubs raising NotImplementedError are caught and reported cleanly on the page.
"""

from pathlib import Path
import subprocess
import sys
import threading

from flask import Blueprint, redirect, request, url_for

from app import config
from modules import eligibility, images, intake, sms

pipeline_bp = Blueprint("pipeline", __name__)

_bot_lock = threading.Lock()
_bot_proc: subprocess.Popen | None = None

_last_results = {
    "intake": "Not run yet",
    "eligibility": "Not run yet",
    "images": "Not run yet",
    "sms": "Not run yet",
    "bot": "Idle",
}

_bot_status = {
    "running": False,
    "pid": None,
    "mode": None,
    "dry_run": False,
    "exit_code": None,
    "last_output": "",
}


def _watch_bot_process(proc: subprocess.Popen) -> None:
    """Collect stdout lines from the bot subprocess until it finishes."""
    lines: list[str] = []
    try:
        if proc.stdout is not None:
            for line in proc.stdout:
                clean = line.rstrip()
                if clean:
                    lines.append(clean)
                    _bot_status["last_output"] = clean
                    _last_results["bot"] = clean
    finally:
        code = proc.wait()
        with _bot_lock:
            _bot_status["running"] = False
            _bot_status["exit_code"] = code
            if lines:
                _last_results["bot"] = f"{lines[-1]} (exit {code})"
            else:
                _last_results["bot"] = f"Bot exited with code {code}"


def get_pipeline_state() -> dict:
    """Return a copy of the latest pipeline step results and bot process state."""
    with _bot_lock:
        if _bot_proc is not None and _bot_proc.poll() is not None:
            _bot_status["running"] = False
            _bot_status["exit_code"] = _bot_proc.returncode
        return {
            "last_results": dict(_last_results),
            "bot_process": dict(_bot_status),
        }


@pipeline_bp.route("/pipeline/intake", methods=["POST"])
def run_intake():
    """Run modules.intake.import_class_list on an uploaded CSV or data/class_list.csv."""
    csv_path = config.CLASS_LIST_CSV
    uploaded = request.files.get("csv_file")
    if uploaded and uploaded.filename:
        uploads_dir = config.DATA_DIR / "uploads"
        uploads_dir.mkdir(parents=True, exist_ok=True)
        safe_name = Path(uploaded.filename).name
        csv_path = uploads_dir / safe_name
        uploaded.save(str(csv_path))

    try:
        result = intake.import_class_list(csv_path)
        _last_results["intake"] = (
            f"Imported: {result.get('imported', 0)}, Errors: {result.get('errors', 0)}"
        )
    except NotImplementedError:
        _last_results["intake"] = "This step is not built yet"
    except Exception as exc:
        _last_results["intake"] = f"Error: {exc}"

    return redirect(url_for("dashboard.dashboard_home"))


@pipeline_bp.route("/pipeline/eligibility", methods=["POST"])
def run_eligibility():
    """Run modules.eligibility.run_checks()."""
    try:
        result = eligibility.run_checks()
        _last_results["eligibility"] = (
            f"READY: {result.get('READY', 0)}, "
            f"DETAILS_MISSING: {result.get('DETAILS_MISSING', 0)}, "
            f"NOT_ELIGIBLE: {result.get('NOT_ELIGIBLE', 0)}"
        )
    except NotImplementedError:
        _last_results["eligibility"] = "This step is not built yet"
    except Exception as exc:
        _last_results["eligibility"] = f"Error: {exc}"

    return redirect(url_for("dashboard.dashboard_home"))


@pipeline_bp.route("/pipeline/images", methods=["POST"])
def run_images():
    """Run modules.images.process_all()."""
    try:
        result = images.process_all()
        _last_results["images"] = f"Processed: {result}"
    except NotImplementedError:
        _last_results["images"] = "This step is not built yet"
    except Exception as exc:
        _last_results["images"] = f"Error: {exc}"

    return redirect(url_for("dashboard.dashboard_home"))


@pipeline_bp.route("/pipeline/sms", methods=["POST"])
def run_sms():
    """Run modules.sms.generate_messages(stage)."""
    stage = request.form.get("stage", "ELIGIBLE_NOT_APPLIED").strip()
    try:
        count = sms.generate_messages(stage)
        _last_results["sms"] = f"Generated {count} messages for stage {stage}"
    except NotImplementedError:
        _last_results["sms"] = "This step is not built yet"
    except Exception as exc:
        _last_results["sms"] = f"Error: {exc}"

    return redirect(url_for("dashboard.dashboard_home"))


@pipeline_bp.route("/pipeline/bot", methods=["POST"])
def start_bot():
    """Launch python -m bot.bot as a headed subprocess (one run at a time)."""
    global _bot_proc

    mode = request.form.get("mode", "page").strip()
    if mode not in ("auto", "page"):
        mode = "page"
    dry_run = bool(request.form.get("dry_run"))

    with _bot_lock:
        if _bot_proc is not None and _bot_proc.poll() is None:
            _last_results["bot"] = "A bot run is already in progress."
            return redirect(url_for("dashboard.dashboard_home"))

        cmd = [sys.executable, "-u", "-m", "bot.bot", "--mode", mode]
        if dry_run:
            cmd.append("--dry-run")

        # Inherit stdin so the user can press Enter in the server terminal at end of run,
        # while stdout is captured live for the dashboard status panel.
        _bot_proc = subprocess.Popen(
            cmd,
            cwd=str(config.BASE_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        _bot_status.update(
            {
                "running": True,
                "pid": _bot_proc.pid,
                "mode": mode,
                "dry_run": dry_run,
                "exit_code": None,
                "last_output": f"Started bot (mode={mode}, dry_run={dry_run}, pid={_bot_proc.pid})",
            }
        )
        _last_results["bot"] = _bot_status["last_output"]

        watcher = threading.Thread(
            target=_watch_bot_process,
            args=(_bot_proc,),
            daemon=True,
        )
        watcher.start()

    return redirect(url_for("dashboard.dashboard_home"))
