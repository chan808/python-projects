import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

from crawler_core.capabilities import InventoryProvider
from crawler_core.inventory_runner import InventoryRequest, InventoryRunner
from crawler_core.locks import advisory_file_lock
from crawler_core.run_types import EventKind, SiteAccessDenied
from crawler_core.storage import ExcelProductStore


def _write_main_excel(path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Bags"
    ws.append(["번호", "상품명", "레퍼런스", "색상", "소재", "카테고리", "가격", "사이즈", "설명", "링크"])
    ws.append([1, "Bag", "A1", "", "", "Bags", 100, "", "", "https://example.com/a1"])
    wb.save(path)


class InventoryRunnerTest(unittest.TestCase):
    def test_full_refresh_collects_and_saves_results(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            excel_path = Path(temp_dir) / "Brand.xlsx"
            _write_main_excel(excel_path)
            calls = []
            provider = InventoryProvider("brand", False, lambda driver, sku: calls.append(sku) or ["Store"], "")
            runner = InventoryRunner(
                driver_context_factory=lambda config, required: nullcontext(None),
                provider_resolver=lambda brand: provider,
                sleep_fn=lambda _: None,
            )
            summary = runner.run(
                InventoryRequest("brand", {}, excel_path, ["Bags"], force_refresh=True)
            )
            self.assertIsNone(summary.fatal_error)
            self.assertEqual(summary.success_count, 1)
            self.assertEqual(calls, ["A1"])
            self.assertTrue(summary.output_path.exists())

    def test_retry_then_success(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            excel_path = Path(temp_dir) / "Brand.xlsx"
            _write_main_excel(excel_path)
            attempts = []

            def fetch(driver, sku):
                attempts.append(sku)
                if len(attempts) == 1:
                    raise RuntimeError("temporary")
                return []

            provider = InventoryProvider("brand", False, fetch, "")
            runner = InventoryRunner(
                driver_context_factory=lambda config, required: nullcontext(None),
                provider_resolver=lambda brand: provider,
                sleep_fn=lambda _: None,
            )
            summary = runner.run(
                InventoryRequest("brand", {}, excel_path, ["Bags"], max_attempts=2)
            )
            self.assertEqual(summary.success_count, 1)
            self.assertEqual(len(attempts), 2)

    def test_unsupported_brand_is_fatal(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            excel_path = Path(temp_dir) / "Brand.xlsx"
            _write_main_excel(excel_path)
            runner = InventoryRunner(
                driver_context_factory=lambda config, required: nullcontext(None),
                provider_resolver=lambda brand: None,
                sleep_fn=lambda _: None,
            )
            summary = runner.run(InventoryRequest("x", {}, excel_path, ["Bags"]))
            self.assertIn("지원하지 않는", summary.fatal_error)

    def test_storage_failure_reports_zero_persisted_even_after_fetch_success(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            excel_path = Path(temp_dir) / "Brand.xlsx"
            _write_main_excel(excel_path)
            provider = InventoryProvider("brand", False, lambda driver, sku: [], "")
            runner = InventoryRunner(
                driver_context_factory=lambda config, required: nullcontext(None),
                provider_resolver=lambda brand: provider,
                sleep_fn=lambda _: None,
            )

            events = []
            with patch(
                "crawler_core.inventory_runner.save_stock_results",
                side_effect=OSError("disk full"),
            ):
                summary = runner.run(
                    InventoryRequest(
                        "brand", {}, excel_path, ["Bags"], checkpoint_interval=10
                    ),
                    events.append,
                )

            self.assertEqual(summary.success_count, 1)
            self.assertEqual(summary.persisted_count, 0)
            self.assertIn("disk full", summary.fatal_error)
            self.assertIn(EventKind.RUN_FAILED, {event.kind for event in events})
            self.assertIn("실패", events[-1].message)

    def test_inventory_event_handler_failure_is_isolated(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            excel_path = Path(temp_dir) / "Brand.xlsx"
            _write_main_excel(excel_path)
            provider = InventoryProvider("brand", False, lambda driver, sku: [], "")
            runner = InventoryRunner(
                driver_context_factory=lambda config, required: nullcontext(None),
                provider_resolver=lambda brand: provider,
                sleep_fn=lambda _: None,
            )

            summary = runner.run(
                InventoryRequest("brand", {}, excel_path, ["Bags"]),
                lambda event: (_ for _ in ()).throw(RuntimeError("ui")),
            )

            self.assertIsNone(summary.fatal_error)
            self.assertEqual(summary.persisted_count, 1)
            self.assertTrue(summary.event_errors)

    def test_invalid_request_is_rejected_before_provider_or_browser(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            excel_path = Path(temp_dir) / "Brand.xlsx"
            _write_main_excel(excel_path)
            provider_calls = []
            browser_calls = []
            runner = InventoryRunner(
                driver_context_factory=lambda config, required: (
                    browser_calls.append((config, required)) or nullcontext(None)
                ),
                provider_resolver=lambda brand: provider_calls.append(brand),
                sleep_fn=lambda _: None,
            )

            summary = runner.run(
                InventoryRequest(
                    "brand", {}, excel_path, ["Bags"], delay_sec=-1
                )
            )

            self.assertIn("요청 간격", summary.fatal_error)
            self.assertEqual(provider_calls, [])
            self.assertEqual(browser_calls, [])

    def test_invalid_provider_output_is_retried_and_saved_as_error(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            excel_path = Path(temp_dir) / "Brand.xlsx"
            _write_main_excel(excel_path)
            attempts = []
            provider = InventoryProvider(
                "brand",
                False,
                lambda driver, sku: attempts.append(sku) or "not-a-list",
                "",
            )
            runner = InventoryRunner(
                driver_context_factory=lambda config, required: nullcontext(None),
                provider_resolver=lambda brand: provider,
                sleep_fn=lambda _: None,
            )

            summary = runner.run(
                InventoryRequest("brand", {}, excel_path, ["Bags"], max_attempts=2)
            )

            self.assertEqual(len(attempts), 2)
            self.assertEqual(summary.success_count, 0)
            self.assertEqual(summary.failure_count, 1)
            self.assertEqual(summary.persisted_count, 1)

    def test_whole_run_lock_rejects_a_concurrent_inventory_session(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            excel_path = Path(temp_dir) / "Brand.xlsx"
            _write_main_excel(excel_path)
            provider_calls = []
            provider = InventoryProvider(
                "brand",
                False,
                lambda driver, sku: provider_calls.append(sku) or [],
                "",
            )
            runner = InventoryRunner(
                driver_context_factory=lambda config, required: nullcontext(None),
                provider_resolver=lambda brand: provider,
                sleep_fn=lambda _: None,
            )
            stock_path = excel_path.with_name("Brand_stock.xlsx")
            lock_path = stock_path.with_name(
                f".{stock_path.name}.inventory-run.lock"
            )

            with advisory_file_lock(lock_path):
                summary = runner.run(
                    InventoryRequest("brand", {}, excel_path, ["Bags"])
                )

            self.assertIn("이미 실행 중", summary.fatal_error)
            self.assertEqual(provider_calls, [])

    def test_access_denied_preserves_progress_and_stops_subsequent_stock_requests(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ExcelProductStore(Path(tmp) / "Brand.xlsx")
            name = "Bags"
            store.save_category(name, [{"name": sku, "reference": sku, "category": name, "price": 1,
                                        "url": f"https://example.com/products/{sku}"}
                                       for sku in ("M11111", "M22222", "M33333")])
            calls = []
            def fetch(_, sku):
                calls.append(sku)
                if len(calls) == 2:
                    raise SiteAccessDenied("HTTP 403")
                return ["서울 매장"]
            provider = InventoryProvider("brand", False, fetch, "")
            result = InventoryRunner(provider_resolver=lambda _: provider).run(
                InventoryRequest("brand", {}, store.file_path, [name], delay_sec=0))
            self.assertIn("403", result.fatal_error)
            self.assertEqual(calls, ["M11111", "M22222"])
            self.assertEqual((result.total_count, result.success_count, result.failure_count, result.persisted_count),
                             (3, 1, 1, 2))
            book = load_workbook(result.output_path, read_only=True)
            try:
                self.assertEqual(book[name].max_row, 3)
                self.assertIn("오류", book[name]["C3"].value)
            finally:
                book.close()


if __name__ == "__main__":
    unittest.main()
