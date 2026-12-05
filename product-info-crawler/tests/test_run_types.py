import unittest

from crawler_core.run_types import CategoryRunResult, CrawlRunSummary


class CrawlRunSummaryTest(unittest.TestCase):
    def test_category_result_keeps_legacy_positional_field_order(self) -> None:
        result = CategoryRunResult(
            "Bags", "success", 1, 2, 3, 4, 5, "message", ["warning"]
        )

        self.assertEqual(result.restored_from_checkpoint, 4)
        self.assertEqual(result.reused_from_export, 5)
        self.assertEqual(result.message, "message")
        self.assertEqual(result.warnings, ["warning"])
        self.assertEqual(result.incomplete_detail_count, 0)

    def test_partial_result_is_saved_but_not_full_success(self) -> None:
        result = CategoryRunResult("Bags", "partial")

        self.assertFalse(result.succeeded)
        self.assertTrue(result.saved_successfully)

    def test_counts_statuses_and_saved_products(self) -> None:
        summary = CrawlRunSummary("brand", "Brand", "out.xlsx")
        summary.categories.extend(
            [
                CategoryRunResult("a", "success", saved_count=3),
                CategoryRunResult("b", "blocked"),
                CategoryRunResult("c", "error"),
            ]
        )
        self.assertEqual(summary.success_count, 1)
        self.assertEqual(summary.blocked_count, 1)
        self.assertEqual(summary.failure_count, 1)
        self.assertEqual(summary.saved_count, 3)
        summary.finish()
        self.assertTrue(summary.finished_at)


if __name__ == "__main__":
    unittest.main()
