"""Unit tests for modules/intake.py."""

import csv
from pathlib import Path
import tempfile
import unittest

from app import db
from modules import intake


def _write_csv(path: Path, rows: list[list[str]]) -> None:
    headers = [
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
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        writer.writerows(rows)


class IntakeTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp_dir.name)
        self.test_db = self.tmp_path / "test_intake.db"
        db.init_db(self.test_db)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_valid_csv_and_mobile_normalization(self):
        csv_path = self.tmp_path / "valid.csv"
        _write_csv(
            csv_path,
            [
                [
                    "108100001",
                    "Asha Rao",
                    "Female",
                    "2012-05-14",
                    "gen",
                    "Mohan Rao",
                    "+91 98765 43210",
                    "250000",
                    "75.5",
                    "government",
                    "108100001.jpg",
                    "108100001_sig.jpg",
                ],
                [
                    "108100002",
                    "Bharath Gowda",
                    "Male",
                    "2012-08-20",
                    "OBC",
                    "Raju Gowda",
                    "09123456789",
                    "0",
                    "100",
                    "aided",
                    "108100002.jpg",
                    "108100002_sig.jpg",
                ],
            ],
        )

        res = intake.import_class_list(csv_path, db_path=self.test_db)
        self.assertEqual(res, {"imported": 2, "errors": 0})

        s1 = db.get_student("108100001", db_path=self.test_db)
        s2 = db.get_student("108100002", db_path=self.test_db)
        self.assertEqual(s1["mobile"], "9876543210")
        self.assertEqual(s1["category"], "GEN")
        self.assertEqual(s1["status"], db.STATUS_IMPORTED)
        self.assertEqual(s2["mobile"], "9123456789")

    def test_collects_all_errors_per_row_and_duplicates(self):
        csv_path = self.tmp_path / "invalid.csv"
        _write_csv(
            csv_path,
            [
                [
                    "108100010",
                    "Valid Student",
                    "Female",
                    "2012-01-15",
                    "SC",
                    "Parent One",
                    "9000000010",
                    "180000",
                    "60.0",
                    "government",
                    "p1.jpg",
                    "s1.jpg",
                ],
                # Duplicate in file + bad mobile + bad marks + negative income + bad category + bad dob
                [
                    "108100010",
                    "",
                    "Male",
                    "2012-15-99",
                    "INVALID",
                    "Parent Two",
                    "12345",
                    "-100",
                    "105.5",
                    "government",
                    "p2.jpg",
                    "s2.jpg",
                ],
            ],
        )

        res = intake.import_class_list(csv_path, db_path=self.test_db)
        self.assertEqual(res, {"imported": 1, "errors": 1})

        errors = db.list_import_errors(db_path=self.test_db)
        self.assertEqual(len(errors), 1)
        reason = errors[0]["reason"]
        self.assertIn("Missing required field", reason)
        self.assertIn("Duplicate SATS ID in file", reason)
        self.assertIn("Invalid mobile", reason)
        self.assertIn("Invalid dob", reason)
        self.assertIn("Invalid category", reason)
        self.assertIn("Invalid annual_income", reason)
        self.assertIn("Invalid class7_percent", reason)

    def test_reimport_does_not_duplicate_db_rows(self):
        csv_path = self.tmp_path / "reimport.csv"
        _write_csv(
            csv_path,
            [
                [
                    "108100020",
                    "Kiran Kumar",
                    "Male",
                    "2012-03-10",
                    "ST",
                    "Suresh Kumar",
                    "9000000020",
                    "200000",
                    "55.0",
                    "local_body",
                    "p20.jpg",
                    "s20.jpg",
                ]
            ],
        )

        first = intake.import_class_list(csv_path, db_path=self.test_db)
        self.assertEqual(first, {"imported": 1, "errors": 0})

        second = intake.import_class_list(csv_path, db_path=self.test_db)
        self.assertEqual(second, {"imported": 0, "errors": 1})
        self.assertEqual(len(db.list_students(db_path=self.test_db)), 1)
        errors = db.list_import_errors(db_path=self.test_db)
        self.assertIn("Duplicate SATS ID already in database", errors[0]["reason"])


if __name__ == "__main__":
    unittest.main()
