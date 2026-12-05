from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from crawler_core import WriteMode


SCENARIO_APP = Path(__file__).with_name("ui_run_completion_app.py")


class MainRunCompletionUiTests(unittest.TestCase):
    @staticmethod
    def _run_scenario(scenario: str, output_path: Path) -> AppTest:
        with patch.dict(
            os.environ,
            {
                "MAIN_UI_TEST_SCENARIO": scenario,
                "MAIN_UI_TEST_OUTPUT": str(output_path),
            },
        ):
            return AppTest.from_file(SCENARIO_APP, default_timeout=15).run()

    def test_blocked_crawl_hides_existing_stale_file_and_is_not_complete(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            stale_path = Path(temp_dir) / "Brand.xlsx"
            stale_path.write_bytes(b"old workbook")
            app = self._run_scenario("crawl_blocked", stale_path)

        self.assertFalse(app.exception)
        self.assertEqual(app.get("progress")[0].value, 0.0)
        self.assertEqual(len(app.get("download_button")), 0)

    def test_successful_crawl_offers_only_the_current_run_output(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output_path = Path(temp_dir) / "Brand.xlsx"
            output_path.write_bytes(b"new workbook")
            app = self._run_scenario("crawl_success", output_path)

        self.assertFalse(app.exception)
        self.assertEqual(app.get("progress")[0].value, 100)
        self.assertEqual(len(app.get("download_button")), 1)

    def test_failed_inventory_hides_existing_stale_file_and_is_not_complete(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            stale_path = Path(temp_dir) / "Brand_stock.xlsx"
            stale_path.write_bytes(b"old stock workbook")
            app = self._run_scenario("inventory_failed", stale_path)

        self.assertFalse(app.exception)
        self.assertEqual(app.get("progress")[0].value, 0.0)
        self.assertEqual(len(app.get("download_button")), 0)

    def test_inventory_checkpoint_written_this_run_is_labeled_as_partial_output(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output_path = Path(temp_dir) / "Brand_stock.xlsx"
            output_path.write_bytes(b"current partial stock workbook")
            app = self._run_scenario("inventory_partial", output_path)

        self.assertFalse(app.exception)
        self.assertEqual(app.get("progress")[0].value, 50)
        download = app.get("download_button")
        self.assertEqual(len(download), 1)
        self.assertIn("부분 저장", download[0].proto.label)

    def test_all_failed_inventory_lookups_do_not_show_one_hundred_percent(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output_path = Path(temp_dir) / "Brand_stock.xlsx"
            output_path.write_bytes(b"current error results")
            app = self._run_scenario("inventory_all_failed", output_path)

        self.assertFalse(app.exception)
        self.assertEqual(app.get("progress")[0].value, 0.0)
        download = app.get("download_button")
        self.assertEqual(len(download), 1)
        self.assertIn("부분 저장", download[0].proto.label)

    def test_unsafe_overwrite_key_is_scoped_to_target_and_brand(self) -> None:
        app = AppTest.from_file("main.py", default_timeout=15).run()
        self.assertFalse(app.exception)

        brand_id = app.selectbox[0].value
        storage_target = app.radio[0].value
        app.selectbox[1].set_value(WriteMode.OVERWRITE).run(timeout=15)

        self.assertFalse(app.exception)
        unsafe_checkbox = next(
            checkbox
            for checkbox in app.checkbox
            if checkbox.key and checkbox.key.startswith("allow_unsafe_overwrite_")
        )
        self.assertEqual(
            unsafe_checkbox.key,
            f"allow_unsafe_overwrite_{storage_target}_{brand_id}",
        )


if __name__ == "__main__":
    unittest.main()
