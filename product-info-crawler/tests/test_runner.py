import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path

from crawler_core.checkpoints import CheckpointStore
from crawler_core.models import ProductRecord, WriteMode
from crawler_core.run_types import CrawlRequest, EventKind
from crawler_core.runner import CrawlRunner
from crawler_core.storage import ExcelProductStore


class _SaveResult:
    def __init__(self, written_count: int):
        self.written_count = written_count
        self.message = "ok"


class _MemoryStore:
    output_location = "memory://products"

    def __init__(self, existing=None):
        self.rows = list(existing or [])
        self.save_calls = []

    def load_category(self, _category):
        return list(self.rows)

    def save_category(self, category, products, mode, **kwargs):
        self.save_calls.append((category, products, mode, kwargs))
        self.rows = list(products)
        return _SaveResult(len(products))


class _Scraper:
    requires_driver = False

    def __init__(self, driver, config):
        self.last_scroll_note = ""

    def parse_category(self, category, url):
        return [
            {
                "category": category,
                "name": "Bag",
                "reference": "A1",
                "price": 100,
                "url": url + "/a1",
                "colors": "Black",
            }
        ]

    def enrich_with_details(self, products, on_progress=None, on_checkpoint=None):
        products[0]["description"] = "Detail"
        products[0]["_detail_done"] = True
        products[0]["_detail_status"] = "complete"
        if on_progress:
            on_progress(1, 1, "Bag")
        if on_checkpoint:
            on_checkpoint(products)
        return products, 0


class _IncompleteScraper(_Scraper):
    def parse_category(self, category, url):
        products = super().parse_category(category, url)
        self.last_scroll_note = "스크롤 미완료"
        return products


def _request(mode="upsert"):
    return CrawlRequest(
        brand_id="brand",
        brand_name="Brand",
        scraper_key="brand",
        config={
            "project_root": ".",
            "categories": {"Bags": "https://example.com/bags"},
            "scraping_settings": {
                "fetch_detail": True,
                "detail_checkpoint_interval": 1,
                "inter_category_delay_sec": 0,
            },
        },
        selected_categories=["Bags"],
        write_mode=mode,
    )


class CrawlRunnerTest(unittest.TestCase):
    def _runner(self, temp_dir, scraper_cls=_Scraper):
        return CrawlRunner(
            CheckpointStore(Path(temp_dir)),
            driver_context_factory=lambda config, required: nullcontext(None),
            scraper_resolver=lambda key: scraper_cls,
            sleep_fn=lambda _: None,
        )

    def test_runs_detail_checkpoint_and_final_save(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            events = []
            store = _MemoryStore()
            summary = self._runner(temp_dir).run(_request(), store, events.append)
            self.assertEqual(summary.success_count, 1)
            self.assertEqual(summary.partial_count, 0)
            self.assertEqual(summary.saved_count, 1)
            self.assertEqual(store.rows[0].description, "Detail")
            self.assertFalse(CheckpointStore(Path(temp_dir)).list_checkpoints())
            self.assertIn(EventKind.DETAIL_PROGRESS, {event.kind for event in events})

    def test_reuses_existing_exported_details(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            existing = ProductRecord.from_mapping(
                {
                    "category": "Bags",
                    "name": "Old",
                    "reference": "A1",
                    "price": 90,
                    "url": "https://example.com/bags/a1",
                    "description": "Existing detail",
                }
            )
            store = _MemoryStore([existing])
            summary = self._runner(temp_dir).run(_request(), store)
            self.assertEqual(summary.categories[0].reused_from_export, 1)

    def test_incomplete_scroll_blocks_overwrite_before_store_call(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = _MemoryStore()
            summary = self._runner(temp_dir, _IncompleteScraper).run(
                _request(WriteMode.OVERWRITE.value), store
            )
            self.assertEqual(summary.blocked_count, 1)
            self.assertFalse(store.save_calls)

    def test_incomplete_scroll_is_partial_when_safe_upsert_is_saved(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = _MemoryStore()

            summary = self._runner(temp_dir, _IncompleteScraper).run(
                _request(WriteMode.UPSERT.value), store
            )

            self.assertEqual(summary.partial_count, 1)
            self.assertEqual(summary.success_count, 0)
            self.assertEqual(len(store.rows), 1)

    def test_sudden_drop_is_partial_when_safe_upsert_preserves_existing_data(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            existing = [
                ProductRecord.from_mapping(
                    {
                        "category": "Bags",
                        "name": f"Existing {index}",
                        "reference": "A1" if index == 0 else f"E{index}",
                        "price": 100,
                        "url": (
                            "https://example.com/bags/a1"
                            if index == 0
                            else f"https://example.com/bags/e{index}"
                        ),
                    }
                )
                for index in range(4)
            ]
            store = ExcelProductStore(Path(temp_dir) / "Brand.xlsx")
            store.save_category("Bags", existing, WriteMode.OVERWRITE)

            summary = self._runner(temp_dir).run(_request(), store)

            self.assertEqual(summary.partial_count, 1)
            self.assertEqual(summary.success_count, 0)
            self.assertEqual(len(store.load_category("Bags")), 4)
            self.assertTrue(
                any("급감" in warning for warning in summary.categories[0].warnings)
            )

    def test_category_error_is_reported_without_fatal_run_error(self) -> None:
        class BrokenScraper(_Scraper):
            def parse_category(self, category, url):
                raise RuntimeError("blocked")

        with tempfile.TemporaryDirectory() as temp_dir:
            summary = self._runner(temp_dir, BrokenScraper).run(_request(), _MemoryStore())
            self.assertEqual(summary.failure_count, 1)
            self.assertIsNone(summary.fatal_error)

    def test_missing_identity_blocks_upsert(self) -> None:
        class MissingIdentityScraper(_Scraper):
            def parse_category(self, category, url):
                product = super().parse_category(category, url)[0]
                product["reference"] = ""
                product["url"] = ""
                return [product]

        with tempfile.TemporaryDirectory() as temp_dir:
            store = _MemoryStore()
            summary = self._runner(temp_dir, MissingIdentityScraper).run(_request(), store)
            self.assertEqual(summary.blocked_count, 1)
            self.assertFalse(store.save_calls)

    def test_empty_first_crawl_is_blocked_without_creating_an_export(self) -> None:
        class EmptyScraper(_Scraper):
            def parse_category(self, category, url):
                return []

        with tempfile.TemporaryDirectory() as temp_dir:
            store = _MemoryStore()

            summary = self._runner(temp_dir, EmptyScraper).run(_request(), store)

            self.assertEqual(summary.blocked_count, 1)
            self.assertFalse(store.save_calls)
            self.assertTrue(
                any("상품이 없습니다" in message for message in summary.categories[0].quality_messages)
            )

    def test_detail_failure_keeps_checkpoint_for_retry(self) -> None:
        class PartialScraper(_Scraper):
            def enrich_with_details(self, products, on_progress=None, on_checkpoint=None):
                products[0]["_detail_status"] = "failed"
                products[0]["_detail_error"] = "timeout"
                if on_checkpoint:
                    on_checkpoint(products)
                return products, 1

        with tempfile.TemporaryDirectory() as temp_dir:
            checkpoint_store = CheckpointStore(Path(temp_dir))
            summary = self._runner(temp_dir, PartialScraper).run(_request(), _MemoryStore())

            self.assertEqual(summary.partial_count, 1)
            self.assertEqual(summary.success_count, 0)
            self.assertEqual(summary.categories[0].detail_failures, 1)
            self.assertIsNotNone(checkpoint_store.load("brand", "Bags"))

    def test_invalid_request_is_rejected_before_browser_start(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            browser_calls = []
            runner = CrawlRunner(
                CheckpointStore(Path(temp_dir)),
                driver_context_factory=lambda config, required: (
                    browser_calls.append((config, required)) or nullcontext(None)
                ),
                scraper_resolver=lambda key: _Scraper,
                sleep_fn=lambda _: None,
            )
            request = _request()
            request.selected_categories = ["Unknown"]

            summary = runner.run(request, _MemoryStore())

            self.assertIn("설정에 없는", summary.fatal_error)
            self.assertEqual(browser_calls, [])

    def test_invalid_write_mode_is_rejected_before_browser_start(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            browser_calls = []
            runner = CrawlRunner(
                CheckpointStore(Path(temp_dir)),
                driver_context_factory=lambda config, required: (
                    browser_calls.append((config, required)) or nullcontext(None)
                ),
                scraper_resolver=lambda key: _Scraper,
                sleep_fn=lambda _: None,
            )
            request = _request("not-a-mode")

            summary = runner.run(request, _MemoryStore())

            self.assertIn("지원하지 않는 저장 모드", summary.fatal_error)
            self.assertEqual(browser_calls, [])

    def test_listing_only_run_does_not_delete_detail_checkpoint(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            checkpoint_store = CheckpointStore(Path(temp_dir))
            checkpoint_store.save(
                "brand", "Bags", "https://example.com/bags", [{"reference": "A1"}]
            )
            request = _request()
            request.config["scraping_settings"]["fetch_detail"] = False

            summary = self._runner(temp_dir).run(request, _MemoryStore())

            self.assertEqual(summary.success_count, 1)
            self.assertIsNotNone(checkpoint_store.load("brand", "Bags"))

    def test_checkpoint_cleanup_failure_does_not_reverse_committed_save(self) -> None:
        class CleanupFailureStore(CheckpointStore):
            def clear(self, brand_id, category_name):
                raise OSError("cleanup denied")

        with tempfile.TemporaryDirectory() as temp_dir:
            runner = CrawlRunner(
                CleanupFailureStore(Path(temp_dir)),
                driver_context_factory=lambda config, required: nullcontext(None),
                scraper_resolver=lambda key: _Scraper,
                sleep_fn=lambda _: None,
            )
            store = _MemoryStore()

            summary = runner.run(_request(), store)

            self.assertEqual(summary.success_count, 1)
            self.assertEqual(summary.failure_count, 0)
            self.assertEqual(len(store.rows), 1)
            self.assertTrue(any("정리" in item for item in summary.categories[0].warnings))

    def test_event_handler_failure_is_isolated_from_data_commit(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = _MemoryStore()

            def broken_handler(_event):
                raise RuntimeError("ui disconnected")

            summary = self._runner(temp_dir).run(_request(), store, broken_handler)

            self.assertEqual(summary.success_count, 1)
            self.assertEqual(len(store.rows), 1)
            self.assertTrue(summary.event_errors)

    def test_failed_checkpoint_takes_priority_over_export_reuse(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            checkpoint_store = CheckpointStore(Path(temp_dir))
            checkpoint_store.save(
                "brand",
                "Bags",
                "https://example.com/bags",
                [{
                    "reference": "A1",
                    "url": "https://example.com/bags/a1",
                    "_detail_status": "failed",
                    "_detail_error": "timeout",
                }],
            )
            existing = ProductRecord.from_mapping({
                "category": "Bags",
                "name": "Old",
                "reference": "A1",
                "price": 90,
                "url": "https://example.com/bags/a1",
                "description": "Stale detail",
            })

            summary = self._runner(temp_dir).run(_request(), _MemoryStore([existing]))

            self.assertEqual(summary.categories[0].reused_from_export, 0)

    def test_completed_checkpoint_takes_priority_over_older_export_details(self) -> None:
        class ResumeAwareScraper(_Scraper):
            def enrich_with_details(self, products, on_progress=None, on_checkpoint=None):
                return products, 0

        with tempfile.TemporaryDirectory() as temp_dir:
            checkpoint_store = CheckpointStore(Path(temp_dir))
            checkpoint_store.save(
                "brand",
                "Bags",
                "https://example.com/bags",
                [{
                    "reference": "A1",
                    "url": "https://example.com/bags/a1",
                    "description": "Checkpoint new",
                    "_detail_done": True,
                    "_detail_status": "complete",
                }],
            )
            existing = ProductRecord.from_mapping({
                "category": "Bags",
                "name": "Old",
                "reference": "A1",
                "price": 90,
                "url": "https://example.com/bags/a1",
                "description": "Export old",
            })
            store = _MemoryStore([existing])

            summary = self._runner(temp_dir, ResumeAwareScraper).run(_request(), store)

            self.assertEqual(summary.categories[0].restored_from_checkpoint, 1)
            self.assertEqual(summary.categories[0].reused_from_export, 0)
            self.assertEqual(store.rows[0].description, "Checkpoint new")

    def test_incomplete_detail_retry_blocks_overwrite_and_preserves_export(self) -> None:
        class FailedRetryScraper(_Scraper):
            def enrich_with_details(self, products, on_progress=None, on_checkpoint=None):
                products[0].pop("_detail_done", None)
                products[0]["_detail_status"] = "failed"
                products[0]["_detail_error"] = "retry timeout"
                if on_checkpoint:
                    on_checkpoint(products)
                return products, 1

        with tempfile.TemporaryDirectory() as temp_dir:
            checkpoint_store = CheckpointStore(Path(temp_dir))
            checkpoint_store.save(
                "brand",
                "Bags",
                "https://example.com/bags",
                [{
                    "reference": "A1",
                    "url": "https://example.com/bags/a1",
                    "_detail_status": "failed",
                }],
            )
            existing = ProductRecord.from_mapping({
                "category": "Bags",
                "name": "Old",
                "reference": "A1",
                "price": 90,
                "url": "https://example.com/bags/a1",
                "description": "Valuable existing detail",
                "material": "Leather",
            })
            store = _MemoryStore([existing])

            summary = self._runner(temp_dir, FailedRetryScraper).run(
                _request(WriteMode.OVERWRITE.value), store
            )

            self.assertEqual(summary.blocked_count, 1)
            self.assertFalse(store.save_calls)
            self.assertEqual(store.rows[0].description, "Valuable existing detail")

    def test_unsafe_override_cannot_replace_export_with_incomplete_details(self) -> None:
        class FailedDetailScraper(_Scraper):
            def enrich_with_details(self, products, on_progress=None, on_checkpoint=None):
                products[0]["_detail_status"] = "failed"
                products[0].pop("_detail_done", None)
                return products, 1

        with tempfile.TemporaryDirectory() as temp_dir:
            existing = ProductRecord.from_mapping({
                "category": "Bags",
                "name": "Old",
                "reference": "A1",
                "price": 90,
                "url": "https://example.com/bags/a1",
                "description": "Valuable existing detail",
            })
            store = _MemoryStore([existing])
            request = _request(WriteMode.OVERWRITE.value)
            request.allow_unsafe_overwrite = True

            summary = self._runner(temp_dir, FailedDetailScraper).run(request, store)

            self.assertEqual(summary.blocked_count, 1)
            self.assertFalse(store.save_calls)
            self.assertEqual(store.rows[0].description, "Valuable existing detail")


if __name__ == "__main__":
    unittest.main()
