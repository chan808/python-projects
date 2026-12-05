import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from crawler_core import (
    SHEET_HEADERS,
    ExcelProductStore,
    FileLockedError,
    GoogleSheetsProductStore,
    QualityError,
    QualityGateError,
    SchemaMismatchError,
    SheetNameCollisionError,
    WriteMode,
    evaluate_quality,
)
from crawler_core.locks import advisory_file_lock
from crawler_core.schema import product_to_row


def _product(reference, name=None, **overrides):
    raw = {
        "name": name or f"Product {reference}",
        "reference": reference,
        "category": "Bags",
        "price": 1_000_000,
        "url": f"https://example.test/{reference}",
    }
    raw.update(overrides)
    return raw


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class ExcelProductStoreTest(unittest.TestCase):
    def test_overwrite_creates_schema_and_round_trips_records(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "Brand.xlsx"
            store = ExcelProductStore(path)

            result = store.save_category(
                "Bags",
                [_product("R1"), _product("R2")],
                WriteMode.OVERWRITE,
            )

            self.assertTrue(result.atomic)
            self.assertEqual(result.written_count, 2)
            self.assertEqual(result.final_count, 2)
            self.assertEqual(result.output_location, str(path))
            self.assertIn("덮어쓰기", result.message)
            records = store.load_category("Bags")
            self.assertEqual([record.reference for record in records], ["R1", "R2"])

            workbook = load_workbook(path)
            try:
                worksheet = workbook["Bags"]
                self.assertEqual(
                    tuple(cell.value for cell in worksheet[1]), SHEET_HEADERS
                )
                self.assertEqual(worksheet["A2"].value, 1)
                self.assertEqual(worksheet["A3"].value, 2)
            finally:
                workbook.close()

    def test_upsert_updates_identity_and_preserves_missing_existing_rows(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "Brand.xlsx"
            store = ExcelProductStore(path)
            store.save_category(
                "Bags",
                [_product("R1", name="Old 1"), _product("R2", name="Keep me")],
                WriteMode.OVERWRITE,
            )

            result = store.save_category(
                "Bags",
                [_product("R1", name="Updated 1"), _product("R3", name="New 3")],
                WriteMode.UPSERT,
            )

            records = store.load_category("Bags")
            self.assertEqual(
                [(record.reference, record.name) for record in records],
                [("R1", "Updated 1"), ("R2", "Keep me"), ("R3", "New 3")],
            )
            self.assertEqual(result.updated_count, 1)
            self.assertEqual(result.inserted_count, 1)
            self.assertEqual(result.preserved_count, 1)
            self.assertEqual(result.written_count, 2)

    def test_upsert_uses_url_identity_when_reference_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ExcelProductStore(Path(temp_dir) / "Brand.xlsx")
            store.save_category(
                "Bags",
                [_product("", name="Old", url="https://example.test/url-only")],
                WriteMode.OVERWRITE,
            )

            result = store.save_category(
                "Bags",
                [_product("", name="New", url="https://example.test/url-only")],
                WriteMode.UPSERT,
            )

            records = store.load_category("Bags")
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0].name, "New")
            self.assertEqual(result.updated_count, 1)

    def test_upsert_matches_same_url_when_reference_temporarily_disappears(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ExcelProductStore(Path(temp_dir) / "Brand.xlsx")
            shared_url = "https://example.test/shared"
            store.save_category(
                "Bags",
                [_product("R1", name="Old", url=shared_url)],
                WriteMode.OVERWRITE,
            )

            result = store.save_category(
                "Bags",
                [_product("", name="Updated", url=shared_url)],
                WriteMode.UPSERT,
            )

            records = store.load_category("Bags")
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0].reference, "R1")
            self.assertEqual(records[0].name, "Updated")
            self.assertEqual(result.updated_count, 1)

    def test_upsert_adds_new_reference_to_existing_url_only_row(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ExcelProductStore(Path(temp_dir) / "Brand.xlsx")
            shared_url = "https://example.test/shared"
            store.save_category(
                "Bags",
                [_product("", name="Old", url=shared_url)],
                WriteMode.OVERWRITE,
            )

            store.save_category(
                "Bags",
                [_product("R1", name="Updated", url=shared_url)],
                WriteMode.UPSERT,
            )

            records = store.load_category("Bags")
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0].reference, "R1")

    def test_upsert_keeps_distinct_nonempty_references_on_shared_url(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ExcelProductStore(Path(temp_dir) / "Brand.xlsx")
            shared_url = "https://example.test/shared"
            store.save_category(
                "Bags",
                [_product("R1", url=shared_url)],
                WriteMode.OVERWRITE,
            )

            store.save_category(
                "Bags",
                [_product("R2", url=shared_url)],
                WriteMode.UPSERT,
            )

            self.assertEqual(
                [record.reference for record in store.load_category("Bags")],
                ["R1", "R2"],
            )

    def test_upsert_does_not_erase_existing_details_with_listing_only_blanks(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ExcelProductStore(Path(temp_dir) / "Brand.xlsx")
            store.save_category(
                "Bags",
                [
                    _product(
                        "R1",
                        name="Old name",
                        material="Leather",
                        sizes="Small, Medium",
                        description="Existing detail",
                    )
                ],
                WriteMode.OVERWRITE,
            )

            store.save_category(
                "Bags",
                [
                    _product(
                        "R1",
                        name="New listing name",
                        material="",
                        sizes="",
                        description="",
                        price=1_200_000,
                    )
                ],
                WriteMode.UPSERT,
            )

            record = store.load_category("Bags")[0]
            self.assertEqual(record.name, "New listing name")
            self.assertEqual(record.price, 1_200_000)
            self.assertEqual(record.material, "Leather")
            self.assertEqual(record.sizes, "Small, Medium")
            self.assertEqual(record.description, "Existing detail")

    def test_append_keeps_duplicates_and_input_order(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ExcelProductStore(Path(temp_dir) / "Brand.xlsx")
            store.save_category("Bags", [_product("R1")], WriteMode.APPEND)
            result = store.save_category(
                "Bags",
                [_product("R1", name="Duplicate"), _product("R2")],
                WriteMode.APPEND,
            )

            records = store.load_category("Bags")
            self.assertEqual(
                [(record.reference, record.name) for record in records],
                [("R1", "Product R1"), ("R1", "Duplicate"), ("R2", "Product R2")],
            )
            self.assertEqual(result.written_count, 2)
            self.assertEqual(result.final_count, 3)

    def test_append_preserves_existing_cell_formatting(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "Brand.xlsx"
            store = ExcelProductStore(path)
            store.save_category("Bags", [_product("R1")], WriteMode.APPEND)
            workbook = load_workbook(path)
            workbook["Bags"]["B2"].font = Font(bold=True)
            workbook.save(path)
            workbook.close()

            store.save_category("Bags", [_product("R2")], WriteMode.APPEND)

            workbook = load_workbook(path)
            try:
                self.assertTrue(workbook["Bags"]["B2"].font.bold)
                self.assertEqual(workbook["Bags"]["B3"].value, "Product R2")
            finally:
                workbook.close()

    def test_scraped_formula_like_text_is_not_exported_as_excel_formula(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "Brand.xlsx"
            formula_like_name = '=HYPERLINK("https://bad.test", "click")'
            ExcelProductStore(path).save_category(
                "Bags",
                [_product("R1", name=formula_like_name)],
                WriteMode.OVERWRITE,
            )

            workbook = load_workbook(path, data_only=False)
            try:
                cell = workbook["Bags"]["B2"]
                self.assertEqual(cell.value, formula_like_name)
                self.assertEqual(cell.data_type, "s")
            finally:
                workbook.close()

    def test_header_mismatch_raises_without_changing_a_byte(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "Brand.xlsx"
            workbook = Workbook()
            worksheet = workbook.active
            worksheet.title = "Bags"
            worksheet.append(["custom", "columns"])
            worksheet.append(["must", "survive"])
            workbook.save(path)
            workbook.close()
            before = _digest(path)

            with self.assertRaises(SchemaMismatchError):
                ExcelProductStore(path).save_category(
                    "Bags", [_product("R1")], WriteMode.OVERWRITE
                )

            self.assertEqual(_digest(path), before)

    def test_blank_extra_header_cannot_hide_user_data_outside_schema(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "Brand.xlsx"
            workbook = Workbook()
            worksheet = workbook.active
            worksheet.title = "Bags"
            worksheet.append(list(SHEET_HEADERS))
            worksheet.append(list(product_to_row(_product("R1"), 1)) + ["PRIVATE_NOTE"])
            workbook.save(path)
            workbook.close()
            before = _digest(path)

            with self.assertRaises(SchemaMismatchError):
                ExcelProductStore(path).save_category(
                    "Bags", [_product("R1", name="Updated")], WriteMode.UPSERT
                )

            self.assertEqual(_digest(path), before)
            workbook = load_workbook(path)
            try:
                self.assertEqual(workbook["Bags"]["A2"].value, 1)
                self.assertEqual(workbook["Bags"]["K2"].value, "PRIVATE_NOTE")
            finally:
                workbook.close()

    def test_sanitized_sheet_collision_is_persisted_across_store_instances(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "Brand.xlsx"
            ExcelProductStore(path).save_category(
                "Men/Bags",
                [_product("R1", category="Men/Bags")],
                WriteMode.OVERWRITE,
            )
            before = _digest(path)

            with self.assertRaises(SheetNameCollisionError):
                ExcelProductStore(path).save_category(
                    "Men?Bags", [_product("R2")], WriteMode.UPSERT
                )

            self.assertEqual(_digest(path), before)

    def test_excel_sheet_names_are_collision_checked_case_insensitively(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "Brand.xlsx"
            store = ExcelProductStore(path)
            store.save_category("Bags", [_product("R1")], WriteMode.OVERWRITE)
            before = _digest(path)

            with self.assertRaises(SheetNameCollisionError):
                store.save_category("bags", [_product("R2")], WriteMode.UPSERT)

            self.assertEqual(_digest(path), before)

    def test_quality_gate_blocks_incomplete_overwrite_without_file_change(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "Brand.xlsx"
            store = ExcelProductStore(path)
            store.save_category(
                "Bags", [_product("R1"), _product("R2")], WriteMode.OVERWRITE
            )
            before = _digest(path)
            report = evaluate_quality(
                [_product("R3")],
                previous_count=2,
                incomplete_scroll=True,
            )

            with self.assertRaises(QualityGateError):
                store.save_category(
                    "Bags",
                    [_product("R3")],
                    WriteMode.OVERWRITE,
                    quality_report=report,
                )

            self.assertEqual(_digest(path), before)
            self.assertEqual(
                [record.reference for record in store.load_category("Bags")],
                ["R1", "R2"],
            )

    def test_store_rejects_record_category_mismatch_for_upsert(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "Brand.xlsx"
            store = ExcelProductStore(path)
            store.save_category("Bags", [_product("R1")], WriteMode.OVERWRITE)
            before = _digest(path)

            with self.assertRaises(QualityGateError):
                store.save_category(
                    "Bags",
                    [_product("R2", category="Shoes")],
                    WriteMode.UPSERT,
                )

            self.assertEqual(_digest(path), before)

    def test_same_size_identity_churn_is_protected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "Brand.xlsx"
            store = ExcelProductStore(path)
            existing = [_product(f"OLD-{index}") for index in range(5)]
            incoming = [_product(f"NEW-{index}") for index in range(5)]
            store.save_category("Bags", existing, WriteMode.OVERWRITE)
            before = _digest(path)

            with self.assertRaises(QualityGateError):
                store.save_category("Bags", incoming, WriteMode.OVERWRITE)
            self.assertEqual(_digest(path), before)

            store.save_category(
                "Bags",
                incoming,
                WriteMode.OVERWRITE,
                allow_unsafe_overwrite=True,
            )
            self.assertEqual(
                [record.reference for record in store.load_category("Bags")],
                [f"NEW-{index}" for index in range(5)],
            )

    def test_stale_quality_report_is_rejected_without_file_change(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "Brand.xlsx"
            store = ExcelProductStore(path)
            store.save_category("Bags", [_product("R1")], WriteMode.OVERWRITE)
            before = _digest(path)
            stale_report = evaluate_quality(
                [_product("R2")], previous_count=99
            )

            with self.assertRaises(QualityError):
                store.save_category(
                    "Bags",
                    [_product("R2")],
                    WriteMode.OVERWRITE,
                    quality_report=stale_report,
                )

            self.assertEqual(_digest(path), before)

    def test_quality_report_without_previous_count_cannot_bypass_drop_gate(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "Brand.xlsx"
            store = ExcelProductStore(path)
            existing = [_product(f"R{index}") for index in range(10)]
            store.save_category("Bags", existing, WriteMode.OVERWRITE)
            before = _digest(path)
            incomplete_report = evaluate_quality([_product("NEW")])

            with self.assertRaises(QualityGateError):
                store.save_category(
                    "Bags",
                    [_product("NEW")],
                    WriteMode.OVERWRITE,
                    quality_report=incomplete_report,
                )

            self.assertEqual(_digest(path), before)
            self.assertEqual(len(store.load_category("Bags")), 10)

    def test_store_never_weakens_callers_stricter_drop_threshold(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "Brand.xlsx"
            store = ExcelProductStore(path)
            existing = [_product(f"R{index}") for index in range(10)]
            store.save_category("Bags", existing, WriteMode.OVERWRITE)
            incoming = [_product(f"N{index}") for index in range(7)]
            strict_report = evaluate_quality(
                incoming,
                previous_count=10,
                sudden_drop_ratio=0.8,
            )

            with self.assertRaises(QualityGateError):
                store.save_category(
                    "Bags",
                    incoming,
                    WriteMode.OVERWRITE,
                    quality_report=strict_report,
                )

            self.assertEqual(len(store.load_category("Bags")), 10)

    def test_explicit_override_allows_unsafe_overwrite_and_keeps_warning(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "Brand.xlsx"
            store = ExcelProductStore(path)
            store.save_category("Bags", [_product("R1")], WriteMode.OVERWRITE)
            report = evaluate_quality(
                [_product("R2")], incomplete_scroll=True
            )

            result = store.save_category(
                "Bags",
                [_product("R2")],
                WriteMode.OVERWRITE,
                quality_report=report,
                allow_unsafe_overwrite=True,
            )

            self.assertTrue(any("스크롤" in warning for warning in result.warnings))
            self.assertEqual(store.load_category("Bags")[0].reference, "R2")

    def test_atomic_replace_uses_sibling_temp_and_leaves_no_temp_files(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "Brand.xlsx"
            store = ExcelProductStore(path)
            real_replace = os.replace
            calls = []

            def tracking_replace(source, destination):
                calls.append((Path(source), Path(destination)))
                self.assertEqual(Path(source).parent, path.parent)
                return real_replace(source, destination)

            with patch("crawler_core.storage.os.replace", side_effect=tracking_replace):
                store.save_category("Bags", [_product("R1")], WriteMode.OVERWRITE)

            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][1], path)
            self.assertEqual(list(path.parent.glob(".*.tmp.xlsx")), [])

    def test_failed_replace_preserves_original_and_cleans_temp(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "Brand.xlsx"
            store = ExcelProductStore(path)
            store.save_category("Bags", [_product("R1")], WriteMode.OVERWRITE)
            before = _digest(path)

            with patch(
                "crawler_core.storage.os.replace",
                side_effect=PermissionError("locked"),
            ):
                with self.assertRaises(FileLockedError):
                    store.save_category(
                        "Bags", [_product("R2")], WriteMode.UPSERT
                    )

            self.assertEqual(_digest(path), before)
            self.assertEqual(list(path.parent.glob(".*.tmp.xlsx")), [])
            self.assertEqual(
                list(store.backup_directory.glob("Brand.*.backup.xlsx")), []
            )

    def test_office_and_crawler_locks_are_respected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "Brand.xlsx"
            office_lock = path.with_name(f"~${path.name}")
            office_lock.touch()
            with self.assertRaises(FileLockedError):
                ExcelProductStore(path).save_category(
                    "Bags", [_product("R1")], WriteMode.APPEND
                )
            office_lock.unlink()

            crawler_lock = path.with_name(f".{path.name}.crawler.lock")
            with advisory_file_lock(crawler_lock):
                with self.assertRaises(FileLockedError):
                    ExcelProductStore(path).save_category(
                        "Bags", [_product("R1")], WriteMode.APPEND
                    )

    def test_libreoffice_lock_is_respected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "Brand.xlsx"
            libreoffice_lock = path.with_name(f".~lock.{path.name}#")
            libreoffice_lock.touch()

            with self.assertRaises(FileLockedError):
                ExcelProductStore(path).save_category(
                    "Bags", [_product("R1")], WriteMode.APPEND
                )

    def test_timestamped_backups_keep_only_latest_five(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "Brand.xlsx"
            store = ExcelProductStore(path, backups_to_keep=5)
            store.save_category("Bags", [_product("R0")], WriteMode.OVERWRITE)
            last_result = None
            for index in range(1, 8):
                last_result = store.save_category(
                    "Bags",
                    [_product(f"R{index}")],
                    WriteMode.OVERWRITE,
                )

            backups = list(store.backup_directory.glob("Brand.*.backup.xlsx"))
            self.assertEqual(len(backups), 5)
            self.assertIsNotNone(last_result.backup_path)
            self.assertTrue(last_result.backup_path.exists())


class WorksheetNotFound(Exception):
    pass


class FakeWorksheet:
    def __init__(self, title):
        self.title = title
        self.values = []
        self.calls = []
        self.notes = {}
        self.fail_update = False
        self.fail_note = False

    def row_values(self, row_number):
        if row_number < 1 or row_number > len(self.values):
            return []
        row = list(self.values[row_number - 1])
        while row and row[-1] in (None, ""):
            row.pop()
        return row

    def get_all_values(self):
        return [list(row) for row in self.values]

    def clear(self):
        self.calls.append("clear")
        self.values = []

    def update(self, values, range_name, raw=True):
        self.calls.append(("update", range_name))
        if self.fail_update:
            raise RuntimeError("network failed before update")
        end_row = int(range_name.rsplit("J", 1)[1])
        while len(self.values) < end_row:
            self.values.append([])
        for index, row in enumerate(values):
            self.values[index] = list(row)
        while self.values and not any(
            value not in (None, "") for value in self.values[-1]
        ):
            self.values.pop()

    def append_rows(self, rows, value_input_option="RAW"):
        self.calls.append("append_rows")
        self.values.extend(list(row) for row in rows)

    def update_note(self, cell, content):
        self.calls.append(("update_note", cell))
        if self.fail_note:
            raise RuntimeError("note unavailable")
        self.notes[cell] = content

    def get_note(self, cell):
        return self.notes.get(cell, "")


class FakeSpreadsheet:
    def __init__(self):
        self.title = "Fake products"
        self.url = "https://docs.google.test/fake"
        self.sheets = {}
        self.fail_new_updates = False

    def worksheet(self, title):
        if title not in self.sheets:
            raise WorksheetNotFound(title)
        return self.sheets[title]

    def add_worksheet(self, title, rows, cols):
        worksheet = FakeWorksheet(title)
        worksheet.fail_update = self.fail_new_updates
        self.sheets[title] = worksheet
        return worksheet

    def del_worksheet(self, worksheet):
        self.sheets.pop(worksheet.title, None)


class GoogleSheetsProductStoreTest(unittest.TestCase):
    def test_remote_store_uses_same_upsert_contract_and_marks_non_atomic(self) -> None:
        spreadsheet = FakeSpreadsheet()
        store = GoogleSheetsProductStore(spreadsheet)
        store.save_category(
            "Bags",
            [_product("R1", name="Old"), _product("R2", name="Keep")],
            WriteMode.OVERWRITE,
        )

        result = store.save_category(
            "Bags",
            [_product("R1", name="New"), _product("R3")],
            WriteMode.UPSERT,
        )

        self.assertFalse(result.atomic)
        self.assertTrue(any("원자적이지" in warning for warning in result.warnings))
        self.assertEqual(result.updated_count, 1)
        self.assertEqual(result.inserted_count, 1)
        self.assertEqual(
            [(record.reference, record.name) for record in store.load_category("Bags")],
            [("R1", "New"), ("R2", "Keep"), ("R3", "Product R3")],
        )

    def test_remote_append_does_not_clear_existing_rows(self) -> None:
        spreadsheet = FakeSpreadsheet()
        store = GoogleSheetsProductStore(spreadsheet)
        store.save_category("Bags", [_product("R1")], WriteMode.APPEND)
        worksheet = spreadsheet.sheets["Bags"]
        worksheet.calls.clear()

        store.save_category("Bags", [_product("R2")], WriteMode.APPEND)

        self.assertEqual(
            worksheet.calls,
            ["append_rows", ("update_note", "A1")],
        )
        self.assertEqual(len(store.load_category("Bags")), 2)

    def test_remote_schema_mismatch_never_clears_or_updates(self) -> None:
        spreadsheet = FakeSpreadsheet()
        worksheet = spreadsheet.add_worksheet("Bags", 100, 10)
        worksheet.values = [["custom", "header"], ["keep", "me"]]
        store = GoogleSheetsProductStore(spreadsheet)

        with self.assertRaises(SchemaMismatchError):
            store.save_category("Bags", [_product("R1")], WriteMode.OVERWRITE)

        self.assertEqual(worksheet.values, [["custom", "header"], ["keep", "me"]])
        self.assertEqual(worksheet.calls, [])

    def test_remote_blank_extra_header_cannot_hide_data_outside_schema(self) -> None:
        spreadsheet = FakeSpreadsheet()
        worksheet = spreadsheet.add_worksheet("Bags", 100, 11)
        worksheet.values = [
            list(SHEET_HEADERS) + [""],
            list(product_to_row(_product("R1"), 1)) + ["PRIVATE_NOTE"],
        ]
        store = GoogleSheetsProductStore(spreadsheet)

        with self.assertRaises(SchemaMismatchError):
            store.save_category("Bags", [_product("R1")], WriteMode.UPSERT)

        self.assertEqual(worksheet.values[1][10], "PRIVATE_NOTE")
        self.assertEqual(worksheet.calls, [])

    def test_remote_overwrite_clears_old_rows_beyond_internal_blank_gap(self) -> None:
        spreadsheet = FakeSpreadsheet()
        store = GoogleSheetsProductStore(spreadsheet)
        store.save_category(
            "Bags",
            [_product("R1"), _product("R2")],
            WriteMode.OVERWRITE,
        )
        worksheet = spreadsheet.sheets["Bags"]
        worksheet.values.insert(2, [""] * len(SHEET_HEADERS))

        store.save_category("Bags", [_product("NEW")], WriteMode.OVERWRITE)

        self.assertEqual(
            [record.reference for record in store.load_category("Bags")],
            ["NEW"],
        )

    def test_remote_update_failure_does_not_eagerly_clear_existing_data(self) -> None:
        spreadsheet = FakeSpreadsheet()
        store = GoogleSheetsProductStore(spreadsheet)
        store.save_category("Bags", [_product("R1")], WriteMode.OVERWRITE)
        worksheet = spreadsheet.sheets["Bags"]
        before = worksheet.get_all_values()
        worksheet.calls.clear()
        worksheet.fail_update = True

        with self.assertRaises(RuntimeError):
            store.save_category(
                "Bags",
                [_product("R2")],
                WriteMode.OVERWRITE,
            )

        self.assertEqual(worksheet.get_all_values(), before)
        self.assertNotIn("clear", worksheet.calls)

    def test_failed_first_remote_write_rolls_back_new_empty_worksheet(self) -> None:
        spreadsheet = FakeSpreadsheet()
        spreadsheet.fail_new_updates = True

        with self.assertRaises(RuntimeError):
            GoogleSheetsProductStore(spreadsheet).save_category(
                "Bags", [_product("R1")], WriteMode.OVERWRITE
            )

        self.assertEqual(spreadsheet.sheets, {})

    def test_preexisting_completely_empty_remote_sheet_can_be_initialized(self) -> None:
        spreadsheet = FakeSpreadsheet()
        spreadsheet.add_worksheet("Bags", 100, 10)
        store = GoogleSheetsProductStore(spreadsheet)

        result = store.save_category(
            "Bags", [_product("R1")], WriteMode.OVERWRITE
        )

        self.assertEqual(result.written_count, 1)
        self.assertEqual(store.load_category("Bags")[0].reference, "R1")

    def test_remote_note_failure_is_a_warning_after_data_commit(self) -> None:
        spreadsheet = FakeSpreadsheet()
        store = GoogleSheetsProductStore(spreadsheet)
        store.save_category("Bags", [_product("R1")], WriteMode.APPEND)
        worksheet = spreadsheet.sheets["Bags"]
        worksheet.fail_note = True

        result = store.save_category(
            "Bags", [_product("R2")], WriteMode.APPEND
        )

        self.assertTrue(any("메타데이터" in warning for warning in result.warnings))
        self.assertEqual(len(store.load_category("Bags")), 2)

    def test_remote_quality_gate_does_not_even_create_a_sheet(self) -> None:
        spreadsheet = FakeSpreadsheet()
        store = GoogleSheetsProductStore(spreadsheet)
        report = evaluate_quality([_product("R1")], incomplete_scroll=True)

        with self.assertRaises(QualityGateError):
            store.save_category(
                "Bags",
                [_product("R1")],
                WriteMode.OVERWRITE,
                quality_report=report,
            )

        self.assertEqual(spreadsheet.sheets, {})

    def test_remote_sanitized_collision_is_persisted_across_store_instances(self) -> None:
        spreadsheet = FakeSpreadsheet()
        GoogleSheetsProductStore(spreadsheet).save_category(
            "Men/Bags",
            [_product("R1", category="Men/Bags")],
            WriteMode.APPEND,
        )

        with self.assertRaises(SheetNameCollisionError):
            GoogleSheetsProductStore(spreadsheet).save_category(
                "Men?Bags", [_product("R2")], WriteMode.APPEND
            )


if __name__ == "__main__":
    unittest.main()
