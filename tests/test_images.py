"""Unit tests for modules/images.py."""

from pathlib import Path
import random
import tempfile
import unittest

from PIL import Image, ImageDraw

from app import config, db
from modules import images


def _make_face_photo(path: Path, seed: int = 1) -> None:
    """Create a synthetic portrait with clear face features for Haar detection."""
    rng = random.Random(seed)
    w, h = 480, 560
    img = Image.new("RGB", (w, h), (225, 230, 238))
    pixels = img.load()
    for y in range(h):
        for x in range(w):
            n = rng.randint(-12, 12)
            pixels[x, y] = (220 + n, 226 + n, 234 + n)
    draw = ImageDraw.Draw(img)
    cx, cy = w // 2, int(h * 0.44)
    draw.ellipse((cx - 95, cy - 120, cx + 95, cy + 120), fill=(215, 178, 150), outline=(140, 105, 85), width=2)
    draw.chord((cx - 96, cy - 126, cx + 96, cy - 15), start=180, end=360, fill=(35, 28, 24))
    draw.line((cx - 58, cy - 34, cx - 18, cy - 38), fill=(30, 25, 20), width=6)
    draw.line((cx + 18, cy - 38, cx + 58, cy - 34), fill=(30, 25, 20), width=6)
    draw.ellipse((cx - 54, cy - 22, cx - 22, cy - 4), fill=(248, 248, 248), outline=(50, 45, 45), width=2)
    draw.ellipse((cx + 22, cy - 22, cx + 54, cy - 4), fill=(248, 248, 248), outline=(50, 45, 45), width=2)
    draw.ellipse((cx - 44, cy - 19, cx - 32, cy - 7), fill=(25, 20, 20))
    draw.ellipse((cx + 32, cy - 19, cx + 44, cy - 7), fill=(25, 20, 20))
    draw.line((cx, cy - 10, cx - 5, cy + 24, cx + 5, cy + 28), fill=(150, 112, 90), width=4)
    draw.arc((cx - 32, cy + 40, cx + 32, cy + 68), start=10, end=170, fill=(140, 65, 65), width=5)
    img.save(path, format="JPEG", quality=92)


def _make_no_face_photo(path: Path) -> None:
    img = Image.new("RGB", (400, 400), (200, 210, 220))
    draw = ImageDraw.Draw(img)
    draw.rectangle((40, 40, 360, 360), outline=(50, 60, 70), width=5)
    img.save(path, format="JPEG", quality=90)


def _make_signature(path: Path, seed: int = 1, too_small: bool = False) -> None:
    if too_small:
        # Solid small image that cannot reach 20 KB within 8 resize attempts
        img = Image.new("RGB", (40, 20), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.line((5, 10, 35, 10), fill=(10, 10, 10), width=1)
        img.save(path, format="JPEG", quality=30)
        return
    rng = random.Random(seed)
    w, h = 440, 180
    img = Image.new("RGB", (w, h), (248, 248, 248))
    pixels = img.load()
    for y in range(h):
        for x in range(w):
            n = rng.randint(0, 25)
            pixels[x, y] = (255 - n, 255 - n, 255 - n)
    draw = ImageDraw.Draw(img)
    pts = [(35 + i * 44, rng.randint(45, h - 45)) for i in range(9)]
    draw.line(pts, fill=(15, 25, 85), width=4)
    img.save(path, format="JPEG", quality=92)


class ImagesTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp_dir.name)
        self.test_db = self.tmp_path / "test_images.db"
        self.photos_dir = self.tmp_path / "photos"
        self.sigs_dir = self.tmp_path / "signatures"
        self.proc_dir = self.tmp_path / "processed"
        self.photos_dir.mkdir()
        self.sigs_dir.mkdir()
        self.proc_dir.mkdir()
        db.init_db(self.test_db)
        self.settings = config.load_settings()

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_valid_images_promote_to_ready_only_when_eligible(self):
        _make_face_photo(self.photos_dir / "S1.jpg")
        _make_signature(self.sigs_dir / "S1_sig.jpg")
        _make_face_photo(self.photos_dir / "S2.jpg", seed=2)
        _make_signature(self.sigs_dir / "S2_sig.jpg", seed=2)

        db.upsert_student(
            {
                "sats_id": "S1",
                "student_name": "Eligible Student",
                "photo_file": "S1.jpg",
                "signature_file": "S1_sig.jpg",
                "eligibility_result": "READY",
                "status": db.STATUS_CHECKED,
            },
            db_path=self.test_db,
        )
        db.upsert_student(
            {
                "sats_id": "S2",
                "student_name": "Not Eligible Student",
                "photo_file": "S2.jpg",
                "signature_file": "S2_sig.jpg",
                "eligibility_result": "NOT_ELIGIBLE",
                "status": db.STATUS_CHECKED,
            },
            db_path=self.test_db,
        )

        ok1 = images.process_student(
            "S1",
            db_path=self.test_db,
            photos_dir=self.photos_dir,
            signatures_dir=self.sigs_dir,
            processed_dir=self.proc_dir,
        )
        ok2 = images.process_student(
            "S2",
            db_path=self.test_db,
            photos_dir=self.photos_dir,
            signatures_dir=self.sigs_dir,
            processed_dir=self.proc_dir,
        )
        self.assertTrue(ok1)
        self.assertTrue(ok2)

        s1 = db.get_student("S1", db_path=self.test_db)
        s2 = db.get_student("S2", db_path=self.test_db)
        self.assertEqual(s1["status"], db.STATUS_READY)
        self.assertEqual(s2["status"], db.STATUS_FILES_READY)

        # Verify output JPEG sizes fall within settings.yaml limits
        photo_kb = (self.proc_dir / "S1.jpg").stat().st_size / 1024
        sig_kb = (self.proc_dir / "S1_sig.jpg").stat().st_size / 1024
        self.assertGreaterEqual(photo_kb, self.settings["images"]["photo"]["min_kb"])
        self.assertLessEqual(photo_kb, self.settings["images"]["photo"]["max_kb"])
        self.assertGreaterEqual(sig_kb, self.settings["images"]["signature"]["min_kb"])
        self.assertLessEqual(sig_kb, self.settings["images"]["signature"]["max_kb"])

    def test_no_face_and_too_small_image_fail_cleanly(self):
        _make_no_face_photo(self.photos_dir / "BAD_P.jpg")
        _make_signature(self.sigs_dir / "BAD_S.jpg", too_small=True)

        db.upsert_student(
            {
                "sats_id": "BAD_1",
                "student_name": "Bad Images",
                "photo_file": "BAD_P.jpg",
                "signature_file": "BAD_S.jpg",
                "eligibility_result": "READY",
                "status": db.STATUS_CHECKED,
            },
            db_path=self.test_db,
        )

        summary = images.process_all(
            db_path=self.test_db,
            photos_dir=self.photos_dir,
            signatures_dir=self.sigs_dir,
            processed_dir=self.proc_dir,
        )
        self.assertEqual(summary, {"processed": 1, "ready": 0, "failed": 1})

        stu = db.get_student("BAD_1", db_path=self.test_db)
        self.assertEqual(stu["photo_ok"], 0)
        self.assertEqual(stu["signature_ok"], 0)
        self.assertNotEqual(stu["status"], db.STATUS_READY)
        self.assertFalse((self.proc_dir / "BAD_P.jpg").exists())


if __name__ == "__main__":
    unittest.main()
