import unittest

from crawler_core import (
    COLUMN_SPECS,
    SHEET_HEADERS,
    ProductRecord,
    QualityGateError,
    QualityIssue,
    QualityIssueCode,
    QualityReport,
    SchemaMismatchError,
    WriteMode,
    evaluate_quality,
    product_to_row,
    row_to_product,
    validate_headers,
)


def _product(**overrides):
    raw = {
        "name": "Wallet",
        "reference": "REF-1",
        "category": "Wallets",
        "price": 1_000_000,
        "url": "https://example.test/products/1",
    }
    raw.update(overrides)
    return raw


class ProductRecordTest(unittest.TestCase):
    def test_schema_is_the_single_legacy_ten_column_contract(self) -> None:
        self.assertEqual(
            SHEET_HEADERS,
            (
                "번호",
                "상품명",
                "레퍼런스",
                "색상",
                "소재",
                "카테고리",
                "가격",
                "사이즈",
                "설명",
                "링크",
            ),
        )
        self.assertEqual(tuple(spec.header for spec in COLUMN_SPECS), SHEET_HEADERS)
        self.assertEqual(len(COLUMN_SPECS), 10)

    def test_from_mapping_is_raw_dict_compatible_and_copies_input(self) -> None:
        raw = _product(colors="Black", custom="kept", _scroll_batch=3)
        record = ProductRecord.from_mapping(raw)
        raw["name"] = "Changed later"

        self.assertEqual(record["name"], "Wallet")
        self.assertEqual(record.get("custom"), "kept")
        self.assertEqual(record.metadata, {"_scroll_batch": 3})
        self.assertIsInstance(dict(record), dict)

    def test_internal_metadata_is_opt_in_and_never_in_schema_export(self) -> None:
        record = ProductRecord.from_mapping(
            _product(_scroll_complete=False, _source="listing")
        )

        self.assertNotIn("_scroll_complete", record.to_mapping())
        self.assertFalse(record.to_mapping(include_metadata=True)["_scroll_complete"])
        self.assertEqual(len(product_to_row(record, 1)), 10)
        self.assertNotIn(False, product_to_row(record, 1))

    def test_identity_prefers_reference_then_falls_back_to_url(self) -> None:
        self.assertEqual(ProductRecord.from_mapping(_product()).identity, "REF-1")
        self.assertEqual(
            ProductRecord.from_mapping(_product(reference="")).identity,
            "https://example.test/products/1",
        )
        self.assertEqual(
            ProductRecord.from_mapping(_product(reference=None, url=None)).identity,
            "",
        )

    def test_row_round_trip_is_header_driven(self) -> None:
        row = product_to_row(
            ProductRecord.from_mapping(_product(colors="Black", material="Leather")),
            7,
        )
        restored = row_to_product(SHEET_HEADERS, row)

        self.assertEqual(row[0], 7)
        self.assertEqual(restored.reference, "REF-1")
        self.assertEqual(restored.colors, "Black")
        self.assertEqual(restored.price, 1_000_000)

    def test_schema_mismatch_is_explicit(self) -> None:
        wrong = list(SHEET_HEADERS)
        wrong[1] = "제품명"

        with self.assertRaises(SchemaMismatchError) as raised:
            validate_headers(wrong, location="Wallets")

        self.assertEqual(raised.exception.location, "Wallets")
        self.assertIn("기존 데이터는 변경하지 않았습니다", str(raised.exception))

    def test_empty_trailing_header_cells_are_ignored_but_real_extra_is_not(self) -> None:
        self.assertEqual(validate_headers([*SHEET_HEADERS, None, ""]), SHEET_HEADERS)
        with self.assertRaises(SchemaMismatchError):
            validate_headers([*SHEET_HEADERS, "unexpected"])


class QualityReportTest(unittest.TestCase):
    def test_empty_result_is_never_reported_as_clean(self) -> None:
        report = evaluate_quality([], previous_count=0)

        self.assertTrue(report.has_issue(QualityIssueCode.EMPTY_RESULT))
        self.assertFalse(report.is_clean)
        self.assertFalse(report.can_overwrite)

    def test_quality_report_keeps_legacy_positional_issue_argument(self) -> None:
        issue = QualityIssue(
            QualityIssueCode.MISSING_PRICE,
            "가격 누락",
            blocks_overwrite=False,
        )

        report = QualityReport(1, None, False, (issue,))

        self.assertEqual(report.issues, (issue,))
        self.assertEqual(report.incomplete_detail_count, 0)

    def test_quality_reports_missing_fields_duplicates_drop_and_scroll(self) -> None:
        products = [
            _product(),
            _product(name="", price=""),
            _product(reference="", url="", category=""),
        ]

        report = evaluate_quality(
            products,
            previous_count=10,
            incomplete_scroll=True,
            sudden_drop_ratio=0.5,
        )

        self.assertEqual(report.issue_count(QualityIssueCode.MISSING_NAME), 1)
        self.assertEqual(report.issue_count(QualityIssueCode.MISSING_CATEGORY), 1)
        self.assertEqual(report.issue_count(QualityIssueCode.MISSING_IDENTITY), 1)
        self.assertEqual(report.issue_count(QualityIssueCode.MISSING_PRICE), 1)
        self.assertEqual(report.issue_count(QualityIssueCode.DUPLICATE_IDENTITY), 1)
        self.assertTrue(report.has_issue(QualityIssueCode.SUDDEN_DROP))
        self.assertTrue(report.has_issue(QualityIssueCode.INCOMPLETE_SCROLL))
        self.assertFalse(report.can_overwrite)

    def test_missing_price_is_visible_but_does_not_alone_block_overwrite(self) -> None:
        report = evaluate_quality([_product(price="")])

        self.assertTrue(report.has_issue(QualityIssueCode.MISSING_PRICE))
        self.assertEqual(len(report.warnings), 1)
        self.assertTrue(report.can_overwrite)
        report.raise_for(WriteMode.OVERWRITE)

    def test_excessive_missing_prices_cannot_replace_existing_data(self) -> None:
        products = [
            _product(reference=f"R-{index}", price="")
            for index in range(5)
        ]
        report = evaluate_quality(products, previous_count=5)

        self.assertTrue(
            report.has_issue(QualityIssueCode.EXCESSIVE_MISSING_PRICE)
        )
        self.assertFalse(report.can_overwrite)
        with self.assertRaises(QualityGateError):
            report.raise_for(WriteMode.OVERWRITE, allow_unsafe_overwrite=True)
        report.raise_for(WriteMode.UPSERT)

    def test_non_http_product_url_is_a_structural_error(self) -> None:
        report = evaluate_quality([_product(url="javascript:alert(1)")])

        self.assertTrue(report.has_issue(QualityIssueCode.INVALID_URL))
        self.assertFalse(report.can_overwrite)

    def test_category_mismatch_blocks_every_write_mode(self) -> None:
        report = evaluate_quality(
            [_product(category="Shoes")],
            expected_category="Wallets",
        )

        self.assertTrue(report.has_issue(QualityIssueCode.CATEGORY_MISMATCH))
        for mode in WriteMode:
            with self.subTest(mode=mode):
                with self.assertRaises(QualityGateError):
                    report.raise_for(mode, allow_unsafe_overwrite=True)

    def test_complete_identity_churn_requires_explicit_overwrite_consent(self) -> None:
        report = evaluate_quality(
            [_product(reference=f"NEW-{index}") for index in range(5)],
            previous_count=5,
            previous_identities=[f"OLD-{index}" for index in range(5)],
        )

        self.assertTrue(report.has_issue(QualityIssueCode.LOW_IDENTITY_OVERLAP))
        with self.assertRaises(QualityGateError):
            report.raise_for(WriteMode.OVERWRITE)
        report.raise_for(WriteMode.OVERWRITE, allow_unsafe_overwrite=True)

    def test_incomplete_scroll_blocks_only_overwrite_unless_explicitly_allowed(self) -> None:
        report = evaluate_quality([_product()], incomplete_scroll=True)

        report.raise_for(WriteMode.UPSERT)
        report.raise_for(WriteMode.APPEND)
        with self.assertRaises(QualityGateError):
            report.raise_for(WriteMode.OVERWRITE)
        report.raise_for(WriteMode.OVERWRITE, allow_unsafe_overwrite=True)

    def test_unsafe_overwrite_cannot_bypass_incomplete_details(self) -> None:
        report = evaluate_quality([_product()], incomplete_detail_count=1)

        with self.assertRaises(QualityGateError):
            report.raise_for(WriteMode.OVERWRITE, allow_unsafe_overwrite=True)

    def test_sudden_drop_boundary_is_configurable(self) -> None:
        at_boundary = evaluate_quality(
            [_product(reference=f"R-{index}") for index in range(5)],
            previous_count=10,
            sudden_drop_ratio=0.5,
        )
        below_boundary = evaluate_quality(
            [_product(reference=f"R-{index}") for index in range(4)],
            previous_count=10,
            sudden_drop_ratio=0.5,
        )

        self.assertFalse(at_boundary.has_issue(QualityIssueCode.SUDDEN_DROP))
        self.assertTrue(below_boundary.has_issue(QualityIssueCode.SUDDEN_DROP))

    def test_invalid_quality_arguments_fail_fast(self) -> None:
        with self.assertRaises(ValueError):
            evaluate_quality([], previous_count=-1)
        with self.assertRaises(ValueError):
            evaluate_quality([], sudden_drop_ratio=1.1)


if __name__ == "__main__":
    unittest.main()
