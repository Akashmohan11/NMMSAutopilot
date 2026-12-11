"""Unit tests for modules/eligibility.py."""

from pathlib import Path
import tempfile
import unittest

from app import db
from modules import eligibility


def _add_student(db_path: Path, sats_id: str, **overrides) -> None:
    base = {
        "sats_id": sats_id,
        "student_name": "Test Student",
        "gender": "Female",
        "dob": "2012-05-14",
        "category": "GEN",
        "parent_name": "Test Parent",
        "mobile": "9000000000",
        "annual_income": 200000,
        "class7_percent": 65.0,
        "school_type": "government",
        "photo_file": f"{sats_id}.jpg",
        "signature_file": f"{sats_id}_sig.jpg",
        "status": db.STATUS_IMPORTED,
    }
    base.update(overrides)
    db.upsert_student(base, db_path=db_path)


class EligibilityTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.test_db = Path(self.tmp_dir.name) / "test_elig.db"
        db.init_db(self.test_db)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_inclusive_boundaries(self):
        # Exact passing boundaries: income=350000, GEN=55%, SC=50%, ST=50%
        _add_student(self.test_db, "S_INC_OK", annual_income=350000, class7_percent=55.0, category="GEN")
        _add_student(self.test_db, "S_SC_OK", annual_income=350000, class7_percent=50.0, category="SC")
        _add_student(self.test_db, "S_ST_OK", annual_income=100000, class7_percent=50.0, category="ST")
        # Just outside boundaries
        _add_student(self.test_db, "S_INC_FAIL", annual_income=350001, class7_percent=70.0, category="GEN")
        _add_student(self.test_db, "S_GEN_FAIL", annual_income=200000, class7_percent=54.9, category="OBC")
        _add_student(self.test_db, "S_SC_FAIL", annual_income=200000, class7_percent=49.9, category="SC")

        summary = eligibility.run_checks(db_path=self.test_db)
        self.assertEqual(summary, {"READY": 3, "DETAILS_MISSING": 0, "NOT_ELIGIBLE": 3})

        for sid in ("S_INC_OK", "S_SC_OK", "S_ST_OK"):
            stu = db.get_student(sid, db_path=self.test_db)
            self.assertEqual(stu["eligibility_result"], "READY")
            self.assertEqual(stu["status"], db.STATUS_CHECKED)

        for sid in ("S_INC_FAIL", "S_GEN_FAIL", "S_SC_FAIL"):
            stu = db.get_student(sid, db_path=self.test_db)
            self.assertEqual(stu["eligibility_result"], "NOT_ELIGIBLE")
            self.assertEqual(stu["status"], db.STATUS_CHECKED)

    def test_every_excluded_school_type(self):
        for idx, school_type in enumerate(("kv", "jnv", "residential", "private"), start=1):
            _add_student(self.test_db, f"S_EXCL_{idx}", school_type=school_type)

        summary = eligibility.run_checks(db_path=self.test_db)
        self.assertEqual(summary["NOT_ELIGIBLE"], 4)
        self.assertEqual(summary["READY"], 0)

    def test_details_missing_takes_precedence_over_not_eligible(self):
        # Income exceeds limit AND school_type is private, but dob is missing -> DETAILS_MISSING
        _add_student(
            self.test_db,
            "S_MISSING",
            dob="",
            annual_income=999999,
            school_type="private",
        )

        summary = eligibility.run_checks(db_path=self.test_db)
        self.assertEqual(summary, {"READY": 0, "DETAILS_MISSING": 1, "NOT_ELIGIBLE": 0})
        stu = db.get_student("S_MISSING", db_path=self.test_db)
        self.assertEqual(stu["eligibility_result"], "DETAILS_MISSING")
        self.assertIn("dob", stu["eligibility_reason"])


if __name__ == "__main__":
    unittest.main()
