"""Routes for the Mock KSEAB NMMS Portal (10-step flowchart demo)."""

import csv
from functools import wraps
from pathlib import Path

from flask import (
    Blueprint,
    current_app,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from app import config
from portal import db as portal_db
from portal.fields import (
    SATS_SCHOOL_FIELDS,
    SATS_STUDENT_FIELDS,
    SCHOOL_ENTRY_FIELDS,
)

portal_bp = Blueprint("portal", __name__)


def _db_path() -> Path:
    return Path(current_app.config["PORTAL_DB_PATH"])


def _load_sats_record(sats_id: str) -> dict | None:
    """Look up a student record by SATS ID in data/sats_master.csv."""
    if not config.SATS_MASTER_CSV.exists():
        return None
    with config.SATS_MASTER_CSV.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            if row.get("sats_id", "").strip() == str(sats_id).strip():
                return {k: (v.strip() if v else "") for k, v in row.items()}
    return None


def _validate_jpeg_upload(file_storage, label: str, min_kb: int, max_kb: int) -> tuple[bool, str, int]:
    """Validate uploaded file is a JPEG within the configured KB range."""
    if file_storage is None or not file_storage.filename:
        return False, f"{label} file is required.", 0

    filename = file_storage.filename.lower()
    if not (filename.endswith(".jpg") or filename.endswith(".jpeg")):
        return False, f"{label} must be a JPEG file (.jpg or .jpeg).", 0

    raw = file_storage.read()
    file_storage.seek(0)
    size_bytes = len(raw)

    if len(raw) < 3 or raw[:3] != b"\xff\xd8\xff":
        return False, f"{label} is not a valid JPEG image.", size_bytes

    min_bytes = int(min_kb) * 1024
    max_bytes = int(max_kb) * 1024
    if size_bytes < min_bytes or size_bytes > max_bytes:
        size_kb = size_bytes / 1024
        return (
            False,
            f"{label} size ({size_kb:.1f} KB) must be between {min_kb} KB and {max_kb} KB.",
            size_bytes,
        )

    return True, "", size_bytes


def _login_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not session.get("authenticated"):
            return redirect(url_for("portal.login"))
        return view_func(*args, **kwargs)

    return wrapped


@portal_bp.route("/")
def index():
    """Step 1: Mock KSEAB home page with SSLC Portal -> NMMS Login link."""
    return render_template("index.html")


@portal_bp.route("/login", methods=["GET", "POST"])
def login():
    """Step 2: School login with U-DISE code and default password."""
    error = None
    if request.method == "POST":
        settings = config.load_settings()["portal"]
        udise_code = request.form.get("udise_code", "").strip()
        password = request.form.get("password", "").strip()
        if udise_code == str(settings["udise_code"]) and password == str(settings["password"]):
            session["pending_udise"] = udise_code
            session["authenticated"] = False
            return redirect(url_for("portal.otp"))
        error = "Invalid U-DISE Code or Password."
    return render_template("login.html", error=error)


@portal_bp.route("/otp", methods=["GET", "POST"])
def otp():
    """Step 3 & 4: OTP verification (human enters demo OTP manually)."""
    if not session.get("pending_udise"):
        return redirect(url_for("portal.login"))

    error = None
    if request.method == "POST":
        settings = config.load_settings()["portal"]
        entered_otp = request.form.get("otp", "").strip()
        if entered_otp == str(settings["otp"]):
            session["authenticated"] = True
            session["udise_code"] = session["pending_udise"]
            return redirect(url_for("portal.dashboard"))
        error = "Invalid OTP. Please check the demo OTP and try again."
    return render_template("otp.html", error=error, udise_code=session["pending_udise"])


@portal_bp.route("/logout")
def logout():
    """Clear the current school session."""
    session.clear()
    return redirect(url_for("portal.index"))


@portal_bp.route("/dashboard")
@_login_required
def dashboard():
    """Step 4 continued: Click on NMMS Application Form."""
    return render_template("dashboard.html", udise_code=session.get("udise_code"))


@portal_bp.route("/apply", methods=["GET", "POST"])
@_login_required
def sats_lookup():
    """Step 5: Enter SATS ID and click VIEW to fetch fields 1 to 11."""
    error = None
    sats_id = request.values.get("sats_id", "").strip()
    if request.method == "POST" or sats_id:
        if not sats_id:
            error = "Please enter a SATS ID."
        else:
            record = _load_sats_record(sats_id)
            if record is None:
                error = f"SATS ID '{sats_id}' was not found in sats_master.csv."
            else:
                return redirect(url_for("portal.application_form", sats_id=sats_id))
    return render_template("sats_lookup.html", error=error, sats_id=sats_id)


def _parse_and_validate_submission(img_cfg: dict, require_uploads: bool):
    """Collect Sl. No. 12-31 inputs, uploads, and declaration from request."""
    form_values = {}
    errors = []

    for field in SCHOOL_ENTRY_FIELDS:
        val = request.form.get(field["name"], "").strip()
        form_values[field["name"]] = val
        if field.get("required") and not val:
            errors.append(f"Sl. No. {field['sl_no']} ({field['label']}) is required.")

    photo_file = request.files.get("photo")
    sig_file = request.files.get("signature")

    photo_info = None
    if require_uploads or (photo_file and photo_file.filename):
        ok, err, size = _validate_jpeg_upload(
            photo_file,
            "Student Photo",
            img_cfg["photo"]["min_kb"],
            img_cfg["photo"]["max_kb"],
        )
        if not ok:
            errors.append(err)
        else:
            photo_info = (photo_file.filename, size)

    sig_info = None
    if require_uploads or (sig_file and sig_file.filename):
        ok, err, size = _validate_jpeg_upload(
            sig_file,
            "Student Signature",
            img_cfg["signature"]["min_kb"],
            img_cfg["signature"]["max_kb"],
        )
        if not ok:
            errors.append(err)
        else:
            sig_info = (sig_file.filename, size)

    if not request.form.get("declaration"):
        errors.append("You must accept the HM / Principal declaration checkbox.")

    return form_values, photo_info, sig_info, errors


@portal_bp.route("/apply/form/<sats_id>", methods=["GET", "POST"])
@_login_required
def application_form(sats_id: str):
    """Steps 6 to 10: Read-only SATS fields (1-11), editable fields (12-31), uploads, declaration."""
    sats_record = _load_sats_record(sats_id)
    if sats_record is None:
        return (
            render_template(
                "sats_lookup.html",
                error=f"SATS ID '{sats_id}' was not found in sats_master.csv.",
                sats_id=sats_id,
            ),
            404,
        )

    settings = config.load_settings()
    img_cfg = settings["images"]
    form_values = {f["name"]: f.get("default", "") for f in SCHOOL_ENTRY_FIELDS}

    if request.method == "POST":
        form_values, photo_info, sig_info, errors = _parse_and_validate_submission(
            img_cfg, require_uploads=True
        )
        existing = portal_db.get_application(sats_id, db_path=_db_path())
        if existing is not None:
            errors.insert(
                0,
                f"Duplicate submission rejected: SATS ID '{sats_id}' has already been submitted.",
            )

        if errors:
            status_code = 409 if existing is not None else 400
            return (
                render_template(
                    "application_form.html",
                    sats=sats_record,
                    school_fields=SATS_SCHOOL_FIELDS,
                    student_fields=SATS_STUDENT_FIELDS,
                    entry_fields=SCHOOL_ENTRY_FIELDS,
                    form_values=form_values,
                    img_cfg=img_cfg,
                    errors=errors,
                    mode="create",
                ),
                status_code,
            )

        portal_db.save_application(
            sats_id=sats_id,
            sats_data=sats_record,
            form_data=form_values,
            photo_filename=photo_info[0],
            photo_size_bytes=photo_info[1],
            signature_filename=sig_info[0],
            signature_size_bytes=sig_info[1],
            db_path=_db_path(),
        )
        return render_template(
            "submitted.html",
            sats_id=sats_id,
            student_name=sats_record.get("student_name", ""),
            action_message="Application submitted & Record Saved Successfully",
        )

    return render_template(
        "application_form.html",
        sats=sats_record,
        school_fields=SATS_SCHOOL_FIELDS,
        student_fields=SATS_STUDENT_FIELDS,
        entry_fields=SCHOOL_ENTRY_FIELDS,
        form_values=form_values,
        img_cfg=img_cfg,
        errors=[],
        mode="create",
    )


@portal_bp.route("/application/<sats_id>/print")
@_login_required
def print_application(sats_id: str):
    """Printable view of a submitted application."""
    app_record = portal_db.get_application(sats_id, db_path=_db_path())
    if app_record is None:
        return "Application not found", 404
    return render_template(
        "print_view.html",
        record=app_record,
        school_fields=SATS_SCHOOL_FIELDS,
        student_fields=SATS_STUDENT_FIELDS,
        entry_fields=SCHOOL_ENTRY_FIELDS,
    )


@portal_bp.route("/application/<sats_id>/edit", methods=["GET", "POST"])
@_login_required
def edit_application(sats_id: str):
    """Edit an already-submitted NMMS application (EDIT -> SAVE)."""
    app_record = portal_db.get_application(sats_id, db_path=_db_path())
    if app_record is None:
        return "Application not found", 404

    settings = config.load_settings()
    img_cfg = settings["images"]
    form_values = dict(app_record["form_data"])

    if request.method == "POST":
        form_values, photo_info, sig_info, errors = _parse_and_validate_submission(
            img_cfg, require_uploads=False
        )

        if errors:
            return (
                render_template(
                    "application_form.html",
                    sats=app_record["sats_data"],
                    school_fields=SATS_SCHOOL_FIELDS,
                    student_fields=SATS_STUDENT_FIELDS,
                    entry_fields=SCHOOL_ENTRY_FIELDS,
                    form_values=form_values,
                    img_cfg=img_cfg,
                    errors=errors,
                    mode="edit",
                    existing=app_record,
                ),
                400,
            )

        portal_db.update_application(
            sats_id=sats_id,
            form_data=form_values,
            photo_filename=photo_info[0] if photo_info else None,
            photo_size_bytes=photo_info[1] if photo_info else None,
            signature_filename=sig_info[0] if sig_info else None,
            signature_size_bytes=sig_info[1] if sig_info else None,
            db_path=_db_path(),
        )
        return render_template(
            "submitted.html",
            sats_id=sats_id,
            student_name=app_record["student_name"],
            action_message="Updated Application Saved Successfully",
        )

    return render_template(
        "application_form.html",
        sats=app_record["sats_data"],
        school_fields=SATS_SCHOOL_FIELDS,
        student_fields=SATS_STUDENT_FIELDS,
        entry_fields=SCHOOL_ENTRY_FIELDS,
        form_values=form_values,
        img_cfg=img_cfg,
        errors=[],
        mode="edit",
        existing=app_record,
    )


@portal_bp.route("/applications")
def list_applications():
    """List all submitted applications in portal.db for verification."""
    apps = portal_db.list_applications(db_path=_db_path())
    return render_template("applications.html", applications=apps)


@portal_bp.route("/portal/reset", methods=["GET", "POST"])
def reset_portal():
    """Clear portal.db so repeat test runs start clean."""
    portal_db.reset_portal_db(db_path=_db_path())
    return render_template("reset.html")
