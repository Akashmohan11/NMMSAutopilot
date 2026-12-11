"""Seed synthetic READY students and JPEG files for standalone bot testing.

Run via: python -m tools.seed_demo
"""

import csv
import io
from pathlib import Path
import random

from PIL import Image, ImageDraw

from app import config, db


def _make_textured_image(width: int, height: int, seed_text: str, is_photo: bool) -> Image.Image:
    """Create a deterministic synthetic image with enough detail to compress into target KB."""
    rng = random.Random(seed_text)
    img = Image.new("RGB", (width, height), (245, 245, 245) if not is_photo else (210, 225, 240))
    pixels = img.load()

    # Add fine deterministic texture so JPEG size responds predictably to quality
    for y in range(height):
        for x in range(width):
            if is_photo:
                r = (x * 3 + y * 5 + rng.randint(0, 45)) % 256
                g = (x * 7 + y * 2 + rng.randint(0, 45)) % 256
                b = (x * 2 + y * 7 + rng.randint(0, 45)) % 256
            else:
                # Light background with darker ink-like strokes
                noise = rng.randint(0, 35)
                r = 255 - noise
                g = 255 - noise
                b = 255 - noise
            pixels[x, y] = (r, g, b)

    draw = ImageDraw.Draw(img)
    if is_photo:
        draw.ellipse((width // 4, height // 6, 3 * width // 4, 2 * height // 3), outline=(40, 40, 80), width=4)
        draw.text((20, height - 30), f"DEMO {seed_text}", fill=(20, 20, 20))
    else:
        for i in range(6):
            x0 = 20 + i * (width // 7)
            y0 = rng.randint(25, height - 35)
            x1 = x0 + (width // 6)
            y1 = rng.randint(25, height - 35)
            draw.line((x0, y0, x1, y1), fill=(15, 25, 70), width=3)
        draw.text((15, 10), f"SIGN {seed_text}", fill=(15, 25, 70))

    return img


def _save_jpeg_in_kb_range(
    out_path: Path,
    seed_text: str,
    min_kb: int,
    max_kb: int,
    is_photo: bool,
) -> int:
    """Save a synthetic JPEG whose byte size falls within [min_kb*1024, max_kb*1024]."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    min_bytes = min_kb * 1024
    max_bytes = max_kb * 1024

    base_w, base_h = (360, 440) if is_photo else (400, 160)
    for scale in (1.0, 1.25, 1.5, 0.85, 2.0):
        w = int(base_w * scale)
        h = int(base_h * scale)
        img = _make_textured_image(w, h, seed_text, is_photo=is_photo)
        for quality in range(95, 20, -5):
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=quality)
            size = buf.tell()
            if min_bytes <= size <= max_bytes:
                out_path.write_bytes(buf.getvalue())
                return size

    raise RuntimeError(
        f"Could not generate JPEG for {out_path.name} within {min_kb}-{max_kb} KB"
    )


def seed_demo(
    csv_path: Path | None = None,
    db_path: Path | None = None,
    processed_dir: Path | None = None,
) -> int:
    """Insert the 5 sample students as READY and create valid synthetic JPEGs."""
    source_csv = Path(csv_path) if csv_path else config.CLASS_LIST_CSV
    target_dir = Path(processed_dir) if processed_dir else config.PROCESSED_DIR
    settings = config.load_settings()
    img_cfg = settings["images"]

    db.init_db(db_path=db_path)

    count = 0
    with source_csv.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            sats_id = row["sats_id"].strip()
            photo_name = row["photo_file"].strip()
            sig_name = row["signature_file"].strip()

            _save_jpeg_in_kb_range(
                target_dir / photo_name,
                seed_text=f"photo_{sats_id}",
                min_kb=int(img_cfg["photo"]["min_kb"]),
                max_kb=int(img_cfg["photo"]["max_kb"]),
                is_photo=True,
            )
            _save_jpeg_in_kb_range(
                target_dir / sig_name,
                seed_text=f"sig_{sats_id}",
                min_kb=int(img_cfg["signature"]["min_kb"]),
                max_kb=int(img_cfg["signature"]["max_kb"]),
                is_photo=False,
            )

            db.upsert_student(
                {
                    "sats_id": sats_id,
                    "student_name": row["student_name"].strip(),
                    "gender": row["gender"].strip(),
                    "dob": row["dob"].strip(),
                    "category": row["category"].strip(),
                    "parent_name": row["parent_name"].strip(),
                    "mobile": row["mobile"].strip(),
                    "annual_income": int(row["annual_income"]),
                    "class7_percent": float(row["class7_percent"]),
                    "school_type": row["school_type"].strip(),
                    "photo_file": photo_name,
                    "signature_file": sig_name,
                    "photo_ok": 1,
                    "signature_ok": 1,
                    "eligibility_result": "READY",
                    "eligibility_reason": "Seeded for standalone bot demo",
                    "status": db.STATUS_IMPORTED,
                },
                db_path=db_path,
            )
            db.refresh_ready(sats_id, db_path=db_path)
            count += 1

    return count


if __name__ == "__main__":
    seeded = seed_demo()
    print(f"Seeded {seeded} READY students and synthetic JPEGs into {config.PROCESSED_DIR}")
