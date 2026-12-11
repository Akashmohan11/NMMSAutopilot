"""End-to-end headless Playwright tests for bot/bot.py."""

from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

from app import config, db
from bot.bot import _validate_mock_portal_url, run_bot
from portal import create_portal_app, db as portal_db
from tools.measure_bot import measure_bot
from tools.seed_demo import seed_demo


class BotEndToEndTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_dir = tempfile.TemporaryDirectory()
        cls.tmp_path = Path(cls.tmp_dir.name)
        cls.test_portal_db = cls.tmp_path / "test_portal.db"

        cls.portal_app = create_portal_app(portal_db_path=cls.test_portal_db)
        cls.server = make_server("127.0.0.1", 0, cls.portal_app)
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()

        cls.settings = config.load_settings()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"
        cls.test_settings = {
            **cls.settings,
            "portal": {**cls.settings["portal"], "base_url": cls.base_url},
        }

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.server_thread.join(timeout=5)
        cls.tmp_dir.cleanup()

    def setUp(self):
        portal_db.reset_portal_db(db_path=self.test_portal_db)
        self.test_db = self.tmp_path / f"{self._testMethodName}.db"
        seed_demo(db_path=self.test_db)

    def _login_in_test_only(self, page):
        """Perform portal login and OTP entry inside test code only (never in bot.py)."""
        portal_cfg = self.settings["portal"]
        page.goto(f"{self.base_url}/login", timeout=10_000)
        page.fill("#udise_code", str(portal_cfg["udise_code"]))
        page.fill("#password", str(portal_cfg["password"]))
        page.click("#login_submit")
        page.wait_for_selector("#otp", timeout=10_000)
        page.fill("#otp", str(portal_cfg["otp"]))
        page.click("#otp_submit")
        page.wait_for_selector("#open_nmms_form", timeout=10_000)

    def test_refuses_non_localhost_url(self):
        with self.assertRaises(ValueError):
            _validate_mock_portal_url("https://kseab.karnataka.gov.in")

    def test_bot_submits_four_flags_mismatch_and_skips_rerun(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context()
            page = context.new_page()
            try:
                self._login_in_test_only(page)

                with patch("bot.bot.config.load_settings", return_value=self.test_settings):
                    # First run: 4 matching students submitted, 108000004 flagged NEEDS_REVIEW
                    result = run_bot(dry_run=False, page=page, db_path=self.test_db)
                    self.assertEqual(result["submitted"], 4)
                    self.assertEqual(result["needs_review"], 1)
                    self.assertEqual(result["skipped"], 0)

                    mismatch_student = db.get_student("108000004", db_path=self.test_db)
                    self.assertEqual(mismatch_student["status"], db.STATUS_NEEDS_REVIEW)

                    for sats_id in ("108000001", "108000002", "108000003", "108000005"):
                        st = db.get_student(sats_id, db_path=self.test_db)
                        self.assertEqual(st["status"], db.STATUS_SUBMITTED)

                    portal_apps = portal_db.list_applications(db_path=self.test_portal_db)
                    self.assertEqual(len(portal_apps), 4)

                    stats = measure_bot(
                        db_path=self.test_db,
                        portal_db_path=self.test_portal_db,
                    )
                    self.assertEqual(stats["exact_matches"], 4)
                    self.assertEqual(stats["first_try_ok"], 4)

                    # Second run: must skip the 4 SUBMITTED rows and submit nothing new
                    rerun = run_bot(dry_run=False, page=page, db_path=self.test_db)
                    self.assertEqual(rerun["submitted"], 0)
                    self.assertEqual(rerun["needs_review"], 0)
                    self.assertEqual(rerun["skipped"], 4)
                    self.assertEqual(
                        len(portal_db.list_applications(db_path=self.test_portal_db)),
                        4,
                    )
            finally:
                context.close()
                browser.close()

    def test_dry_run_submits_nothing(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context()
            page = context.new_page()
            try:
                self._login_in_test_only(page)

                with patch("bot.bot.config.load_settings", return_value=self.test_settings):
                    dry_result = run_bot(dry_run=True, page=page, db_path=self.test_db)
                self.assertEqual(dry_result["submitted"], 0)
                self.assertEqual(dry_result["dry_run_ok"], 4)
                self.assertEqual(dry_result["needs_review"], 1)
                self.assertEqual(
                    len(portal_db.list_applications(db_path=self.test_portal_db)),
                    0,
                )
            finally:
                context.close()
                browser.close()


if __name__ == "__main__":
    unittest.main()
