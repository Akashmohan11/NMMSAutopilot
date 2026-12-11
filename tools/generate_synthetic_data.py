"""Seeded synthetic dataset generator for NMMS Autopilot.

Generates synthetic Class 8 student records, matching SATS master records,
placeholder photos/signatures drawn with Pillow (including deliberately bad
images), and a ground_truth.csv listing every injected error.

Usage:
    python -m tools.generate_synthetic_data --seed 42 --records 100 --errors 10
"""

import argparse
import csv
from pathlib import Path
import random

from PIL import Image, ImageDraw

from app import config

CLASS_LIST_COLUMNS = [
    "sats_id",
    "student_name",
    "gender",
    "dob",
    "category",
    "parent_name",
    "mobile",
    "annual_income",
    "class7_percent",
    "school_type",
    "photo_file",
    "signature_file",
]

SATS_MASTER_COLUMNS = [
    "udise_code",
    "school_pincode",
    "school_name",
    "district_name",
    "block_name",
    "sats_id",
    "student_name",
    "gender",
    "dob",
    "category",
    "parent_name",
]

GROUND_TRUTH_COLUMNS = [
    "row_number",
    "sats_id",
    "error_category",
    "detail",
]

DEMO_SEED_ROWS = [
    {
        "sats_id": "108000001",
        "student_name": "Ananya Kulkarni",
        "gender": "Female",
        "dob": "2012-05-14",
        "category": "GEN",
        "parent_name": "Ramesh Kulkarni",
        "mobile": "9000000001",
        "annual_income": "240000",
        "class7_percent": "72.5",
        "school_type": "government",
        "photo_file": "108000001.jpg",
        "signature_file": "108000001_sig.jpg",
    },
    {
        "sats_id": "108000002",
        "student_name": "Darshan Gowda",
        "gender": "Male",
        "dob": "2012-08-21",
        "category": "OBC",
        "parent_name": "Suresh Gowda",
        "mobile": "9000000002",
        "annual_income": "310000",
        "class7_percent": "61.0",
        "school_type": "aided",
        "photo_file": "108000002.jpg",
        "signature_file": "108000002_sig.jpg",
    },
    {
        "sats_id": "108000003",
        "student_name": "Kavya Naik",
        "gender": "Female",
        "dob": "2012-02-10",
        "category": "SC",
        "parent_name": "Manjunath Naik",
        "mobile": "9000000003",
        "annual_income": "180000",
        "class7_percent": "52.0",
        "school_type": "local_body",
        "photo_file": "108000003.jpg",
        "signature_file": "108000003_sig.jpg",
    },
    {
        "sats_id": "108000004",
        "student_name": "Mohammed Irfan",
        "gender": "Male",
        "dob": "2012-11-03",
        "category": "OBC",
        "parent_name": "Abdul Rahim",
        "mobile": "9000000004",
        "annual_income": "420000",
        "class7_percent": "68.0",
        "school_type": "government",
        "photo_file": "108000004.jpg",
        "signature_file": "108000004_sig.jpg",
    },
    {
        "sats_id": "108000005",
        "student_name": "Spoorthi Patil",
        "gender": "Female",
        "dob": "2012-07-19",
        "category": "ST",
        "parent_name": "Basavaraj Patil",
        "mobile": "9000000005",
        "annual_income": "150000",
        "class7_percent": "58.5",
        "school_type": "private",
        "photo_file": "108000005.jpg",
        "signature_file": "108000005_sig.jpg",
    },
]

SYNTHETIC_SCHOOLS = [
    ("29123456789", "560003", "Govt High School Malleshwaram (Demo)", "Bengaluru North", "North-2", "government"),
    ("29123456790", "560010", "Aided High School Rajajinagar (Demo)", "Bengaluru North", "North-1", "aided"),
    ("29123456791", "560040", "BBMP High School Vijayanagar (Demo)", "Bengaluru South", "South-2", "local_body"),
]

FIRST_NAMES_F = ["Aaradhya", "Bhavana", "Chaitra", "Divya", "Harshitha", "Keerthi", "Lakshmi", "Meghana", "Nandini", "Pavithra"]
FIRST_NAMES_M = ["Aditya", "Chethan", "Gaurav", "Harish", "Karthik", "Manoj", "Nikhil", "Pranav", "Rohan", "Varun"]
LAST_NAMES = ["Bhat", "Desai", "Gowda", "Hegde", "Joshi", "Kulkarni", "Naik", "Patil", "Rao", "Shetty"]


def _draw_synthetic_face_photo(out_path: Path, rng: random.Random, has_face: bool = True) -> None:
    """Draw a synthetic portrait photo (or a no-face image if has_face is False)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    w, h = 480, 560
    img = Image.new("RGB", (w, h), (225, 230, 238))
    pixels = img.load()
    for y in range(h):
        for x in range(w):
            n = rng.randint(-12, 12)
            pixels[x, y] = (
                max(0, min(255, 220 + n)),
                max(0, min(255, 226 + n)),
                max(0, min(255, 234 + n)),
            )

    draw = ImageDraw.Draw(img)
    if has_face:
        cx, cy = w // 2, int(h * 0.44)
        # Head/face oval with skin tone
        draw.ellipse((cx - 95, cy - 120, cx + 95, cy + 120), fill=(215, 178, 150), outline=(140, 105, 85), width=2)
        # Hair top
        draw.chord((cx - 96, cy - 126, cx + 96, cy - 15), start=180, end=360, fill=(35, 28, 24))
        # Eyebrows
        draw.line((cx - 58, cy - 34, cx - 18, cy - 38), fill=(30, 25, 20), width=6)
        draw.line((cx + 18, cy - 38, cx + 58, cy - 34), fill=(30, 25, 20), width=6)
        # Eyes (sclera + iris)
        draw.ellipse((cx - 54, cy - 22, cx - 22, cy - 4), fill=(248, 248, 248), outline=(50, 45, 45), width=2)
        draw.ellipse((cx + 22, cy - 22, cx + 54, cy - 4), fill=(248, 248, 248), outline=(50, 45, 45), width=2)
        draw.ellipse((cx - 44, cy - 19, cx - 32, cy - 7), fill=(25, 20, 20))
        draw.ellipse((cx + 32, cy - 19, cx + 44, cy - 7), fill=(25, 20, 20))
        # Nose bridge shadow
        draw.line((cx, cy - 10, cx - 5, cy + 24, cx + 5, cy + 28), fill=(150, 112, 90), width=4)
        # Mouth
        draw.arc((cx - 32, cy + 40, cx + 32, cy + 68), start=10, end=170, fill=(140, 65, 65), width=5)
        # Shoulders
        draw.chord((cx - 165, cy + 125, cx + 165, h + 100), start=180, end=360, fill=(45, 75, 120))
    else:
        # Deliberately no-face geometric pattern
        draw.rectangle((60, 60, w - 60, h - 60), outline=(80, 90, 110), width=6)
        draw.line((60, 60, w - 60, h - 60), fill=(100, 110, 130), width=5)
        draw.text((140, h // 2), "NO FACE PLACEHOLDER", fill=(60, 60, 60))

    img.save(out_path, format="JPEG", quality=92)


def _draw_synthetic_signature(out_path: Path, rng: random.Random, too_small: bool = False) -> None:
    """Draw a synthetic signature JPEG (or a tiny blank/too-small one)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if too_small:
        img = Image.new("RGB", (60, 25), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.line((5, 12, 55, 12), fill=(20, 20, 20), width=1)
        img.save(out_path, format="JPEG", quality=40)
        return

    w, h = 440, 180
    img = Image.new("RGB", (w, h), (248, 248, 248))
    pixels = img.load()
    for y in range(h):
        for x in range(w):
            noise = rng.randint(0, 25)
            pixels[x, y] = (255 - noise, 255 - noise, 255 - noise)

    draw = ImageDraw.Draw(img)
    pts = []
    for i in range(9):
        px = 35 + i * 44
        py = rng.randint(45, h - 45)
        pts.append((px, py))
    draw.line(pts, fill=(15, 25, 85), width=4)
    img.save(out_path, format="JPEG", quality=92)


def generate_dataset(
    seed: int = 42,
    records: int = 100,
    errors: int = 10,
    data_dir: Path | None = None,
) -> dict:
    """Generate synthetic class_list.csv, sats_master.csv, images, and ground_truth.csv."""
    rng = random.Random(seed)
    base = Path(data_dir) if data_dir else config.DATA_DIR
    photos_dir = base / "photos"
    sigs_dir = base / "signatures"
    base.mkdir(parents=True, exist_ok=True)
    photos_dir.mkdir(parents=True, exist_ok=True)
    sigs_dir.mkdir(parents=True, exist_ok=True)

    class_rows: list[dict] = []
    master_rows: list[dict] = []
    ground_truth: list[dict] = []

    categories = ("GEN", "OBC", "SC", "ST")
    bad_image_indices: set[int] = set()
    if records >= 10:
        bad_image_indices = {6, 7}  # 1-based record indices for bad photo / bad signature

    # Pick row indices (after the first 5 demo rows) for injected intake/data errors
    candidate_indices = list(range(6, records + 1))
    rng.shuffle(candidate_indices)
    error_indices = candidate_indices[: min(errors, len(candidate_indices))]
    error_types = [
        "missing_name",
        "bad_mobile",
        "bad_marks",
        "negative_income",
        "bad_category",
        "bad_dob",
        "duplicate_sats_id",
    ]

    for idx in range(1, records + 1):
        row_number = idx + 1  # CSV header is row 1
        if idx <= len(DEMO_SEED_ROWS):
            row = dict(DEMO_SEED_ROWS[idx - 1])
            school = SYNTHETIC_SCHOOLS[idx % len(SYNTHETIC_SCHOOLS)]
            if idx in (1, 4):
                school = SYNTHETIC_SCHOOLS[0]
        else:
            sats_id = f"108{idx:06d}"
            gender = rng.choice(["Female", "Male"])
            first = rng.choice(FIRST_NAMES_F if gender == "Female" else FIRST_NAMES_M)
            last = rng.choice(LAST_NAMES)
            parent_first = rng.choice(FIRST_NAMES_M)
            school = SYNTHETIC_SCHOOLS[(idx - 1) % len(SYNTHETIC_SCHOOLS)]
            category = rng.choice(categories)
            month = rng.randint(1, 12)
            day = rng.randint(1, 28)
            income = rng.choice([120000, 180000, 240000, 310000, 350000, 410000])
            pct = round(rng.uniform(48.0, 92.0), 1)

            row = {
                "sats_id": sats_id,
                "student_name": f"{first} {last}",
                "gender": gender,
                "dob": f"2012-{month:02d}-{day:02d}",
                "category": category,
                "parent_name": f"{parent_first} {last}",
                "mobile": f"9{idx:09d}"[-10:],
                "annual_income": str(income),
                "class7_percent": str(pct),
                "school_type": school[5],
                "photo_file": f"{sats_id}.jpg",
                "signature_file": f"{sats_id}_sig.jpg",
            }

        master_parent = row["parent_name"]
        if row["sats_id"] == "108000004":
            # Preserve intentional SATS parent_name mismatch from SPEC.md
            master_parent = "Abdul Rehman"
            ground_truth.append(
                {
                    "row_number": row_number,
                    "sats_id": row["sats_id"],
                    "error_category": "sats_parent_mismatch",
                    "detail": "class_list parent_name='Abdul Rahim' vs sats_master parent_name='Abdul Rehman'",
                }
            )

        master_rows.append(
            {
                "udise_code": school[0],
                "school_pincode": school[1],
                "school_name": school[2],
                "district_name": school[3],
                "block_name": school[4],
                "sats_id": row["sats_id"],
                "student_name": row["student_name"],
                "gender": row["gender"],
                "dob": row["dob"],
                "category": row["category"],
                "parent_name": master_parent,
            }
        )

        # Inject intake errors on selected rows
        if idx in error_indices:
            err_kind = error_types[error_indices.index(idx) % len(error_types)]
            if err_kind == "missing_name":
                row["student_name"] = ""
            elif err_kind == "bad_mobile":
                row["mobile"] = "12345"
            elif err_kind == "bad_marks":
                row["class7_percent"] = "112.5"
            elif err_kind == "negative_income":
                row["annual_income"] = "-5000"
            elif err_kind == "bad_category":
                row["category"] = "XYZ"
            elif err_kind == "bad_dob":
                row["dob"] = "2012-99-99"
            elif err_kind == "duplicate_sats_id":
                row["sats_id"] = "108000001"

            ground_truth.append(
                {
                    "row_number": row_number,
                    "sats_id": row["sats_id"],
                    "error_category": f"intake_{err_kind}",
                    "detail": f"Injected {err_kind} on row {row_number}",
                }
            )

        class_rows.append(row)

        # Generate placeholder photo & signature
        no_face = idx == 6 and 6 in bad_image_indices
        tiny_sig = idx == 7 and 7 in bad_image_indices
        _draw_synthetic_face_photo(
            photos_dir / row["photo_file"],
            rng=rng,
            has_face=not no_face,
        )
        _draw_synthetic_signature(
            sigs_dir / row["signature_file"],
            rng=rng,
            too_small=tiny_sig,
        )
        if no_face:
            ground_truth.append(
                {
                    "row_number": row_number,
                    "sats_id": row["sats_id"],
                    "error_category": "image_no_face",
                    "detail": f"Deliberate no-face photo {row['photo_file']}",
                }
            )
        if tiny_sig:
            ground_truth.append(
                {
                    "row_number": row_number,
                    "sats_id": row["sats_id"],
                    "error_category": "image_too_small",
                    "detail": f"Deliberate too-small signature {row['signature_file']}",
                }
            )

    with (base / "class_list.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CLASS_LIST_COLUMNS)
        writer.writeheader()
        writer.writerows(class_rows)

    with (base / "sats_master.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SATS_MASTER_COLUMNS)
        writer.writeheader()
        writer.writerows(master_rows)

    with (base / "ground_truth.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=GROUND_TRUTH_COLUMNS)
        writer.writeheader()
        writer.writerows(ground_truth)

    return {
        "records": len(class_rows),
        "errors_injected": len(ground_truth),
        "class_list": str(base / "class_list.csv"),
        "sats_master": str(base / "sats_master.csv"),
        "ground_truth": str(base / "ground_truth.csv"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic NMMS dataset")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    parser.add_argument("--records", type=int, default=100, help="Number of student records")
    parser.add_argument("--errors", type=int, default=10, help="Number of intake errors to inject")
    args = parser.parse_args()

    result = generate_dataset(seed=args.seed, records=args.records, errors=args.errors)
    print(
        f"Generated {result['records']} records ({result['errors_injected']} ground-truth entries) "
        f"into {Path(result['class_list']).parent}"
    )


if __name__ == "__main__":
    main()
