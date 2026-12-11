"""Foundation tests covering main DB helpers, refresh_ready, and Mock Portal."""

import csv
import io
from pathlib import Path
import tempfile
import unittest

from app import config, create_app, db
from modules import eligibility, images, intake, sms
from portal import create_portal_app


def _make_jpeg_bytes(size_bytes: int) -> bytes:
    """Create minimal synthetic JPEG-like bytes starting with JPEG SOI header."""
    header = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00"
    if size_bytes <= len(header) + 2:
        return header + b"\xff\xd9"
    padding = b"\x00" * (size_bytes - len(header) - 2)
    return header + padding + b"\xff\xd9"


def _import_sample_rows_for_test(csv_path: Path, db_path: Path) -> int:
    """Quick test helper to load sample CSV rows into a test database."""
    count = 0
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            db.upsert_student(
                {
                    "sats_id": row["sats_id"].strip(),
                    "student_name": row["student_name"].strip(),
                    "gender": row["gender"].strip(),
                    "dob": row["dob"].strip(),
                    "category": row["category"].strip(),
                    "parent_name": row["parent_name"].strip(),
                    "mobile": row["mobile"].strip(),
                    "annual_income": int(row["annual_income"]),
                    "class7_percent": float(row["class7_percent"]),
                    "school_type": row["school_type"].strip(),
                    "photo_file": row["photo_file"].strip(),
                    "signature_file": row["signature_file"].strip(),
                    "status": db.STATUS_IMPORTED,
                },
                db_path=db_path,
            )
            count += 1
    return count


class FoundationTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp_dir.name)
        self.test_db = self.tmp_path / "test_autopilot.db"
        self.test_portal_db = self.tmp_path / "test_portal.db"
        db.init_db(self.test_db)

        self.portal_app = create_portal_app(portal_db_path=self.test_portal_db)
        self.portal_app.config["TESTING"] = True
        self.client = self.portal_app.test_client()
        self.settings = config.load_settings()

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _login_portal(self):
        portal_cfg = self.settings["portal"]
        resp = self.client.post(
            "/login",
            data={
                "udise_code": portal_cfg["udise_code"],
                "password": portal_cfg["password"],
            },
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/otp", resp.location)

        otp_resp = self.client.post(
            "/otp",
            data={"otp": portal_cfg["otp"]},
            follow_redirects=False,
        )
        self.assertEqual(otp_resp.status_code, 302)
        self.assertIn("/dashboard", otp_resp.location)

    def _valid_form_data(self) -> dict:
        return {
            "school_type": "government",
            "studying_class": "8",
            "medium_of_instruction": "Kannada",
            "area_type": "Urban",
            "disability_status": "None",
            "mobile": "9000000001",
            "annual_income": "240000",
            "class7_percent": "72.5",
            "declaration": "1",
        }

    def test_import_sample_rows_and_refresh_ready(self):
        imported = _import_sample_rows_for_test(config.CLASS_LIST_CSV, self.test_db)
        self.assertEqual(imported, 5)

        students = db.list_students(db_path=self.test_db)
        self.assertEqual(len(students), 5)

        # Initially IMPORTED; refresh_ready must NOT promote without eligibility + images
        self.assertFalse(db.refresh_ready("108000001", db_path=self.test_db))
        self.assertEqual(
            db.get_student("108000001", db_path=self.test_db)["status"],
            db.STATUS_IMPORTED,
        )

        # Only eligibility_result == READY is not enough
        db.update_student(
            "108000001",
            db_path=self.test_db,
            eligibility_result="READY",
            status=db.STATUS_CHECKED,
        )
        self.assertFalse(db.refresh_ready("108000001", db_path=self.test_db))

        # Only photo_ok == 1 without signature_ok == 1 is not enough
        db.update_student("108000001", db_path=self.test_db, photo_ok=1)
        self.assertFalse(db.refresh_ready("108000001", db_path=self.test_db))

        # All 3 satisfied -> promoted to READY
        db.update_student("108000001", db_path=self.test_db, signature_ok=1)
        self.assertTrue(db.refresh_ready("108000001", db_path=self.test_db))
        self.assertEqual(
            db.get_student("108000001", db_path=self.test_db)["status"],
            db.STATUS_READY,
        )

        # Grouped lookup check
        grouped = db.students_by_status(db_path=self.test_db)
        self.assertEqual(len(grouped[db.STATUS_READY]), 1)
        self.assertEqual(len(grouped[db.STATUS_IMPORTED]), 4)

    def test_portal_login_sats_fetch_upload_validation_and_duplicate(self):
        self._login_portal()

        # Step 5: SATS fetch for 108000001
        fetch_resp = self.client.post(
            "/apply",
            data={"sats_id": "108000001"},
            follow_redirects=True,
        )
        self.assertEqual(fetch_resp.status_code, 200)
        self.assertIn(b"Ananya Kulkarni", fetch_resp.data)
        self.assertIn(b"29123456789", fetch_resp.data)

        # Wrong-size photo upload (10 KB < 60 KB) must be rejected on server
        bad_payload = self._valid_form_data()
        bad_payload["photo"] = (io.BytesIO(_make_jpeg_bytes(10 * 1024)), "photo.jpg")
        bad_payload["signature"] = (io.BytesIO(_make_jpeg_bytes(30 * 1024)), "sig.jpg")

        bad_resp = self.client.post(
            "/apply/form/108000001",
            data=bad_payload,
            content_type="multipart/form-data",
        )
        self.assertEqual(bad_resp.status_code, 400)
        self.assertIn(b"must be between 60 KB and 80 KB", bad_resp.data)

        # Valid submission (70 KB photo, 30 KB signature) must succeed
        good_payload = self._valid_form_data()
        good_payload["photo"] = (io.BytesIO(_make_jpeg_bytes(70 * 1024)), "photo.jpg")
        good_payload["signature"] = (io.BytesIO(_make_jpeg_bytes(30 * 1024)), "sig.jpg")

        ok_resp = self.client.post(
            "/apply/form/108000001",
            data=good_payload,
            content_type="multipart/form-data",
        )
        self.assertEqual(ok_resp.status_code, 200)
        self.assertIn(b"Application submitted &amp; Record Saved Successfully", ok_resp.data)

        # Duplicate SATS ID submission must be rejected
        dup_payload = self._valid_form_data()
        dup_payload["photo"] = (io.BytesIO(_make_jpeg_bytes(70 * 1024)), "photo.jpg")
        dup_payload["signature"] = (io.BytesIO(_make_jpeg_bytes(30 * 1024)), "sig.jpg")

        dup_resp = self.client.post(
            "/apply/form/108000001",
            data=dup_payload,
            content_type="multipart/form-data",
        )
        self.assertEqual(dup_resp.status_code, 409)
        self.assertIn(b"Duplicate submission rejected", dup_resp.data)

        # Print, edit, list, and reset routes work cleanly
        print_resp = self.client.get("/application/108000001/print")
        self.assertEqual(print_resp.status_code, 200)
        self.assertIn(b"Ananya Kulkarni", print_resp.data)

        edit_payload = self._valid_form_data()
        edit_payload["annual_income"] = "250000"
        edit_resp = self.client.post(
            "/application/108000001/edit",
            data=edit_payload,
            content_type="multipart/form-data",
        )
        self.assertEqual(edit_resp.status_code, 200)
        self.assertIn(b"Updated Application Saved Successfully", edit_resp.data)

        list_resp = self.client.get("/applications")
        self.assertEqual(list_resp.status_code, 200)
        self.assertIn(b"250000", list_resp.data)

        reset_resp = self.client.post("/portal/reset")
        self.assertEqual(reset_resp.status_code, 200)
        list_after_reset = self.client.get("/applications")
        self.assertIn(b"Total submitted: <strong>0</strong>", list_after_reset.data)

    def test_main_app_and_pipeline_contracts(self):
        main_app = create_app(db_path=self.test_db)
        main_app.config["TESTING"] = True
        client = main_app.test_client()

        home_resp = client.get("/")
        self.assertEqual(home_resp.status_code, 200)
        self.assertIn(b"NMMS Autopilot", home_resp.data)

        health_resp = client.get("/health")
        self.assertEqual(health_resp.status_code, 200)
        self.assertEqual(health_resp.get_json()["status"], "ok")

        intake_res = intake.import_class_list(config.CLASS_LIST_CSV, db_path=self.test_db)
        self.assertIsInstance(intake_res, dict)
        self.assertIn("imported", intake_res)

        elig_res = eligibility.run_checks(db_path=self.test_db)
        self.assertIsInstance(elig_res, dict)
        self.assertIn("READY", elig_res)

        self.assertIsInstance(images.process_student("108000001", db_path=self.test_db), bool)
        img_res = images.process_all(db_path=self.test_db)
        self.assertIsInstance(img_res, dict)

        sms_count = sms.generate_messages("SUBMITTED", db_path=self.test_db)
        self.assertIsInstance(sms_count, int)


if __name__ == "__main__":
    unittest.main()
