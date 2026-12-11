"""Student photo and signature image processor module."""

import io
from pathlib import Path

import cv2
from PIL import Image, ImageChops

from app import config, db

MAX_RESIZE_ATTEMPTS = 8


def _get_face_cascade():
    if not hasattr(cv2, "CascadeClassifier"):
        return None
    cascade_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
    if not cascade_path.is_file():
        return None
    cascade = cv2.CascadeClassifier(str(cascade_path))
    if cascade.empty():
        return None
    return cascade


def _detect_face_fallback(bgr) -> tuple[int, int, int, int] | None:
    """Detect a frontal face region using OpenCV contours + symmetric eye features.

    Used when OpenCV's CascadeClassifier / Haar XMLs are unavailable (e.g. OpenCV 5.x).
    Returns (x, y, w, h) of the largest face or None if no face is found.
    """
    img_h, img_w = bgr.shape[:2]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)

    # Find dark candidate eye/feature blobs via adaptive threshold
    thresh = cv2.adaptiveThreshold(
        blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 10
    )
    contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    eye_candidates: list[tuple[float, float, int, int, int, int]] = []
    min_eye_w = max(6, img_w * 0.025)
    max_eye_w = img_w * 0.22
    for cnt in contours:
        x, y, w, h = cv2.boundingRect(cnt)
        if min_eye_w <= w <= max_eye_w and 4 <= h <= max_eye_w:
            aspect = w / float(h)
            if 0.6 <= aspect <= 3.0:
                eye_candidates.append((x + w / 2.0, y + h / 2.0, x, y, w, h))

    best_box = None
    best_score = 0.0
    for i in range(len(eye_candidates)):
        cx1, cy1, x1, y1, w1, h1 = eye_candidates[i]
        for j in range(i + 1, len(eye_candidates)):
            cx2, cy2, x2, y2, w2, h2 = eye_candidates[j]
            dx = abs(cx2 - cx1)
            dy = abs(cy2 - cy1)
            # Two eyes should be horizontally separated, roughly level, and similar size
            if dx < max(20, img_w * 0.08) or dx > img_w * 0.55:
                continue
            if dy > max(12, dx * 0.25):
                continue
            size_ratio = min(w1 * h1, w2 * h2) / float(max(w1 * h1, w2 * h2))
            if size_ratio < 0.35:
                continue

            # Estimate face bounding box from inter-ocular distance
            mid_x = (cx1 + cx2) / 2.0
            mid_y = (cy1 + cy2) / 2.0
            face_w = int(dx * 2.4)
            face_h = int(face_w * 1.25)
            fx = max(0, int(mid_x - face_w / 2.0))
            fy = max(0, int(mid_y - face_h * 0.38))
            fw = min(img_w - fx, face_w)
            fh = min(img_h - fy, face_h)
            if fw < 40 or fh < 40:
                continue

            # Verify the lower face region has nose/mouth variation (not a flat box)
            lower = gray[fy + int(fh * 0.45) : fy + int(fh * 0.85), fx + int(fw * 0.2) : fx + int(fw * 0.8)]
            if lower.size == 0 or float(lower.std()) < 4.0:
                continue

            score = fw * fh * size_ratio
            if score > best_score:
                best_score = score
                best_box = (fx, fy, fw, fh)

    return best_box


def _detect_and_crop_face(image_path: Path) -> tuple[Image.Image | None, str]:
    """Detect the largest face with OpenCV and crop around it."""
    bgr = cv2.imread(str(image_path))
    if bgr is None:
        return None, f"Could not read photo file: {image_path.name}"

    cascade = _get_face_cascade()
    if cascade is not None:
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        faces = cascade.detectMultiScale(
            gray,
            scaleFactor=1.1,
            minNeighbors=4,
            minSize=(30, 30),
        )
        if len(faces) == 0:
            return None, "No face detected in photo"
        x, y, w, h = max(faces, key=lambda rect: int(rect[2]) * int(rect[3]))
    else:
        face = _detect_face_fallback(bgr)
        if face is None:
            return None, "No face detected in photo"
        x, y, w, h = face

    img_h, img_w = bgr.shape[:2]

    pad_x = int(w * 0.45)
    pad_top = int(h * 0.45)
    pad_bottom = int(h * 0.65)

    x1 = max(0, int(x) - pad_x)
    y1 = max(0, int(y) - pad_top)
    x2 = min(img_w, int(x + w) + pad_x)
    y2 = min(img_h, int(y + h) + pad_bottom)

    cropped_bgr = bgr[y1:y2, x1:x2]
    cropped_rgb = cv2.cvtColor(cropped_bgr, cv2.COLOR_BGR2RGB)
    return Image.fromarray(cropped_rgb), ""


def _trim_signature(image_path: Path) -> tuple[Image.Image | None, str]:
    """Load signature image and trim surrounding uniform whitespace/borders."""
    try:
        with Image.open(image_path) as raw:
            img = raw.convert("RGB")
    except Exception as exc:
        return None, f"Could not read signature file {image_path.name}: {exc}"

    bg = Image.new("RGB", img.size, img.getpixel((0, 0)))
    diff = ImageChops.difference(img, bg)
    bbox = diff.getbbox()
    if bbox is None:
        return None, "Signature image is blank"

    pad = 8
    left = max(0, bbox[0] - pad)
    top = max(0, bbox[1] - pad)
    right = min(img.width, bbox[2] + pad)
    bottom = min(img.height, bbox[3] + pad)
    return img.crop((left, top, right, bottom)), ""


def _jpeg_bytes(img: Image.Image, quality: int, img_format: str = "JPEG") -> bytes:
    buf = io.BytesIO()
    img.save(buf, format=img_format, quality=quality)
    return buf.getvalue()


def _fit_jpeg_to_kb_range(
    img: Image.Image,
    min_kb: int,
    max_kb: int,
    img_format: str = "JPEG",
    max_attempts: int = MAX_RESIZE_ATTEMPTS,
) -> tuple[bytes | None, str]:
    """Tune JPEG quality via binary search and resize up to max_attempts to fit [min_kb, max_kb]."""
    min_bytes = int(min_kb) * 1024
    max_bytes = int(max_kb) * 1024
    current = img.convert("RGB")

    for _attempt in range(max_attempts):
        low_q, high_q = 10, 95
        low_bytes = _jpeg_bytes(current, low_q, img_format)
        if len(low_bytes) > max_bytes:
            # Too big even at lowest quality: downscale
            new_w = max(16, int(current.width * 0.75))
            new_h = max(16, int(current.height * 0.75))
            if (new_w, new_h) == current.size:
                break
            current = current.resize((new_w, new_h), Image.Resampling.LANCZOS)
            continue

        high_bytes = _jpeg_bytes(current, high_q, img_format)
        if len(high_bytes) < min_bytes:
            # Too small even at highest quality: enlarge
            new_w = int(current.width * 1.35) + 1
            new_h = int(current.height * 1.35) + 1
            if new_w > 4000 or new_h > 4000:
                break
            current = current.resize((new_w, new_h), Image.Resampling.LANCZOS)
            continue

        if min_bytes <= len(high_bytes) <= max_bytes:
            return high_bytes, ""
        if min_bytes <= len(low_bytes) <= max_bytes:
            return low_bytes, ""

        # Binary search JPEG quality
        lo, hi = low_q, high_q
        while lo <= hi:
            mid = (lo + hi) // 2
            data = _jpeg_bytes(current, mid, img_format)
            size = len(data)
            if min_bytes <= size <= max_bytes:
                return data, ""
            if size < min_bytes:
                lo = mid + 1
            else:
                hi = mid - 1

        # Fine-grained scale nudge if discrete quality steps straddled the range
        new_w = max(16, int(current.width * 0.92))
        new_h = max(16, int(current.height * 0.92))
        if (new_w, new_h) == current.size:
            break
        current = current.resize((new_w, new_h), Image.Resampling.LANCZOS)

    return None, f"Could not fit {img_format} within {min_kb}-{max_kb} KB after {max_attempts} attempts"


def _process_one_student(
    student: dict,
    img_cfg: dict,
    photos_dir: Path,
    signatures_dir: Path,
    processed_dir: Path,
    db_path: Path | None,
) -> tuple[bool, list[str]]:
    sats_id = student["sats_id"]
    img_format = str(img_cfg.get("format", "JPEG")).upper()
    photo_cfg = img_cfg["photo"]
    sig_cfg = img_cfg["signature"]

    processed_dir.mkdir(parents=True, exist_ok=True)
    reasons: list[str] = []

    photo_ok = 0
    photo_name = (student.get("photo_file") or "").strip()
    if not photo_name:
        reasons.append("Missing photo_file")
    else:
        src_photo = photos_dir / Path(photo_name).name
        if not src_photo.is_file():
            reasons.append(f"Photo file not found: {src_photo.name}")
        else:
            cropped, err = _detect_and_crop_face(src_photo)
            if cropped is None:
                reasons.append(err)
            else:
                encoded, size_err = _fit_jpeg_to_kb_range(
                    cropped,
                    min_kb=int(photo_cfg["min_kb"]),
                    max_kb=int(photo_cfg["max_kb"]),
                    img_format=img_format,
                )
                if encoded is None:
                    reasons.append(f"Photo: {size_err}")
                else:
                    (processed_dir / Path(photo_name).name).write_bytes(encoded)
                    photo_ok = 1

    signature_ok = 0
    sig_name = (student.get("signature_file") or "").strip()
    if not sig_name:
        reasons.append("Missing signature_file")
    else:
        src_sig = signatures_dir / Path(sig_name).name
        if not src_sig.is_file():
            reasons.append(f"Signature file not found: {src_sig.name}")
        else:
            trimmed, err = _trim_signature(src_sig)
            if trimmed is None:
                reasons.append(err)
            else:
                encoded, size_err = _fit_jpeg_to_kb_range(
                    trimmed,
                    min_kb=int(sig_cfg["min_kb"]),
                    max_kb=int(sig_cfg["max_kb"]),
                    img_format=img_format,
                )
                if encoded is None:
                    reasons.append(f"Signature: {size_err}")
                else:
                    (processed_dir / Path(sig_name).name).write_bytes(encoded)
                    signature_ok = 1

    update_fields: dict = {
        "photo_ok": photo_ok,
        "signature_ok": signature_ok,
    }
    if photo_ok == 1 and signature_ok == 1 and student.get("status") != db.STATUS_SUBMITTED:
        update_fields["status"] = db.STATUS_FILES_READY

    db.update_student(sats_id, db_path=db_path, **update_fields)
    db.refresh_ready(sats_id, db_path=db_path)

    if reasons:
        db.add_run_log(
            run_id="images",
            sats_id=sats_id,
            step="image_process",
            outcome="FAILED",
            detail="; ".join(reasons),
            db_path=db_path,
        )

    return (photo_ok == 1 and signature_ok == 1), reasons


def process_student(
    sats_id: str,
    db_path: Path | None = None,
    photos_dir: Path | None = None,
    signatures_dir: Path | None = None,
    processed_dir: Path | None = None,
    settings_path: Path | None = None,
) -> bool:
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
    student = db.get_student(sats_id, db_path=db_path)
    if student is None:
        return False

    settings = config.load_settings(settings_path=settings_path)
    ok, _reasons = _process_one_student(
        student=student,
        img_cfg=settings["images"],
        photos_dir=Path(photos_dir) if photos_dir else config.PHOTOS_DIR,
        signatures_dir=Path(signatures_dir) if signatures_dir else config.SIGNATURES_DIR,
        processed_dir=Path(processed_dir) if processed_dir else config.PROCESSED_DIR,
        db_path=db_path,
    )
    return ok


def process_all(
    db_path: Path | None = None,
    photos_dir: Path | None = None,
    signatures_dir: Path | None = None,
    processed_dir: Path | None = None,
    settings_path: Path | None = None,
) -> dict:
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
        dict: ``{"processed": int, "ready": int, "failed": int}``
    """
    settings = config.load_settings(settings_path=settings_path)
    p_dir = Path(photos_dir) if photos_dir else config.PHOTOS_DIR
    s_dir = Path(signatures_dir) if signatures_dir else config.SIGNATURES_DIR
    out_dir = Path(processed_dir) if processed_dir else config.PROCESSED_DIR

    students = db.list_students(db_path=db_path)
    ready = 0
    failed = 0

    for student in students:
        ok, _reasons = _process_one_student(
            student=student,
            img_cfg=settings["images"],
            photos_dir=p_dir,
            signatures_dir=s_dir,
            processed_dir=out_dir,
            db_path=db_path,
        )
        if ok:
            ready += 1
        else:
            failed += 1

    return {
        "processed": len(students),
        "ready": ready,
        "failed": failed,
    }
