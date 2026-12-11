"""Unit tests for modules/sms.py."""

from pathlib import Path
import re
import tempfile
import unittest

from app import db
from modules import sms

KANNADA_RE = re.compile(r"[\u0c80-\u0cff]")


class SmsTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.test_db = Path(self.tmp_dir.name) / "test_sms.db"
        db.init_db(self.test_db)

        db.upsert_student(
            {
                "sats_id": "108000001",
                "student_name": "Ananya Kulkarni",
                "eligibility_result": "READY",
                "photo_ok": 1,
                "signature_ok": 1,
                "status": db.STATUS_READY,
            },
            db_path=self.test_db,
        )
        db.upsert_student(
            {
                "sats_id": "108000002",
                "student_name": "Darshan Gowda",
                "eligibility_result": "DETAILS_MISSING",
                "photo_ok": 0,
                "signature_ok": 0,
                "status": db.STATUS_CHECKED,
            },
            db_path=self.test_db,
        )
        db.upsert_student(
            {
                "sats_id": "108000003",
                "student_name": "Kavya Naik",
                "eligibility_result": "READY",
                "photo_ok": 1,
                "signature_ok": 1,
                "status": db.STATUS_SUBMITTED,
            },
            db_path=self.test_db,
        )

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_all_five_stages_in_english_and_kannada(self):
        for stage in sms.VALID_STAGES:
            count = sms.generate_messages(stage, db_path=self.test_db)
            self.assertEqual(count, 2, f"Expected 2 messages (en+kn) for stage {stage}")

        logs = db.list_sms(db_path=self.test_db)
        self.assertEqual(len(logs), 10)

        for stage in sms.VALID_STAGES:
            stage_msgs = [m for m in logs if m["stage"] == stage]
            langs = {m["language"] for m in stage_msgs}
            self.assertEqual(langs, {"en", "kn"})

            kn_msg = next(m["message"] for m in stage_msgs if m["language"] == "kn")
            self.assertRegex(kn_msg, KANNADA_RE, f"Missing Kannada characters in {stage}")

            for m in stage_msgs:
                self.assertNotIn("{student_name}", m["message"])
                self.assertNotIn("{sats_id}", m["message"])

    def test_invalid_stage_raises_value_error(self):
        with self.assertRaises(ValueError):
            sms.generate_messages("UNKNOWN_STAGE", db_path=self.test_db)


if __name__ == "__main__":
    unittest.main()
