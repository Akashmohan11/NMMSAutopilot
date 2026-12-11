"""Tests for the main app dashboard, JSON summary, and pipeline stubs."""

from pathlib import Path
import tempfile
import unittest

from app import create_app, db


class DashboardTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.test_db = Path(self.tmp_dir.name) / "test_dashboard.db"
        db.init_db(self.test_db)

        # Seed a few students across statuses, plus import_errors, sms_log, and run_log
        db.upsert_student(
            {
                "sats_id": "108000001",
                "student_name": "Ananya Kulkarni",
                "gender": "Female",
                "dob": "2012-05-14",
                "category": "GEN",
                "parent_name": "Ramesh Kulkarni",
                "mobile": "9000000001",
                "annual_income": 240000,
                "class7_percent": 72.5,
                "school_type": "government",
                "photo_file": "108000001.jpg",
                "signature_file": "108000001_sig.jpg",
                "photo_ok": 1,
                "signature_ok": 1,
                "eligibility_result": "READY",
                "status": db.STATUS_SUBMITTED,
            },
            db_path=self.test_db,
        )
        db.upsert_student(
            {
                "sats_id": "108000004",
                "student_name": "Mohammed Irfan",
                "gender": "Male",
                "dob": "2012-11-03",
                "category": "OBC",
                "parent_name": "Abdul Rahim",
                "mobile": "9000000004",
                "annual_income": 420000,
                "class7_percent": 68.0,
                "school_type": "government",
                "eligibility_result": "NOT_ELIGIBLE",
                "eligibility_reason": "Income exceeds limit",
                "status": db.STATUS_NEEDS_REVIEW,
            },
            db_path=self.test_db,
        )
        db.add_import_error(3, "108000099", "Missing DOB", db_path=self.test_db)
        db.add_sms("108000001", "en", "SUBMITTED", "Application submitted", db_path=self.test_db)
        db.add_run_log(
            "run_test_1",
            None,
            "run_start",
            "RUNNING",
            "mode=page; dry_run=False",
            db_path=self.test_db,
        )
        db.add_run_log(
            "run_test_1",
            "108000001",
            "submit",
            "FIRST_TRY_OK",
            "seconds=1.25; Application submitted",
            db_path=self.test_db,
        )
        db.add_run_log(
            "run_test_1",
            None,
            "run_end",
            "DONE",
            "submitted=1, needs_review=0, skipped=0, dry_run_ok=0",
            db_path=self.test_db,
        )

        self.app = create_app(db_path=self.test_db)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_api_summary_returns_correct_counts(self):
        resp = self.client.get("/api/summary")
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()

        counts = payload["counts"]
        self.assertEqual(counts["total_students"], 2)
        self.assertEqual(counts["status"][db.STATUS_SUBMITTED], 1)
        self.assertEqual(counts["status"][db.STATUS_NEEDS_REVIEW], 1)
        self.assertEqual(counts["eligibility"]["READY"], 1)
        self.assertEqual(counts["eligibility"]["NOT_ELIGIBLE"], 1)
        self.assertEqual(counts["import_errors"], 1)
        self.assertEqual(payload["current_run"]["state"], "idle")

    def test_dashboard_pages_load(self):
        for route, expected_text in (
            ("/dashboard", b"Class Summary"),
            ("/student/108000001", b"Ananya Kulkarni"),
            ("/needs-review", b"Mohammed Irfan"),
            ("/import-errors", b"Missing DOB"),
            ("/runs", b"run_test_1"),
            ("/runs/run_test_1", b"1.25s"),
        ):
            resp = self.client.get(route)
            self.assertEqual(resp.status_code, 200, f"Failed on {route}")
            self.assertIn(expected_text, resp.data, f"Missing content on {route}")

    def test_pipeline_stubs_show_not_built_yet(self):
        for route, form_data in (
            ("/pipeline/intake", {}),
            ("/pipeline/eligibility", {}),
            ("/pipeline/images", {}),
            ("/pipeline/sms", {"stage": "SUBMITTED"}),
        ):
            resp = self.client.post(route, data=form_data, follow_redirects=True)
            self.assertEqual(resp.status_code, 200)
            self.assertIn(b"This step is not built yet", resp.data)


if __name__ == "__main__":
    unittest.main()
