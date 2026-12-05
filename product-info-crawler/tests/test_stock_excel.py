import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

from crawler_core.models import SchemaMismatchError
from crawler_core.schema import SHEET_HEADERS
from crawler_core.locks import advisory_file_lock
from utils.stock_excel import (
    get_stock_excel_path,
    load_processed_category_skus,
    load_processed_skus,
    load_skus_from_main_excel,
    save_stock_results,
)


def _save_legacy_workbook(path: Path, sheet: str = "가방") -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    ws.append(["제품코드", "상품명", "결과", "강남점", "본점"])
    ws.append(["STOCK", "재고 상품", None, "O", None])
    ws.append(["NONE", "품절 상품", "재고없음", None, None])
    ws.append(["ERROR", "오류 상품", "오류: timeout", "O", None])
    ws.append(["PENDING", "미처리 상품", None, None, None])
    ws.append(["UNKNOWN", "알 수 없음", "확인중", None, None])
    wb.save(path)


class StockExcelResumeTest(unittest.TestCase):
    def test_stock_path_is_placed_next_to_main_workbook(self) -> None:
        main_path = Path("C:/reports/Dior.xlsx")
        self.assertEqual(
            get_stock_excel_path(main_path),
            Path("C:/reports/Dior_stock.xlsx"),
        )

    def test_only_success_and_no_stock_rows_are_processed(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "stock.xlsx"
            _save_legacy_workbook(path)

            self.assertEqual(load_processed_skus(path), {"STOCK", "NONE"})
            self.assertEqual(
                load_processed_category_skus(path),
                {("가방", "STOCK"), ("가방", "NONE")},
            )

    def test_error_status_wins_over_stale_store_marker(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "stock.xlsx"
            _save_legacy_workbook(path)

            self.assertNotIn("ERROR", load_processed_skus(path))

    def test_latest_duplicate_sku_error_wins_over_older_success(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "stock.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "가방"
            ws.append(["제품코드", "상품명", "결과", "청담점"])
            ws.append(["DUP", "과거 성공", "재고 없음", None])
            ws.append(["DUP", "최신 오류", "오류: timeout", None])
            wb.save(path)
            wb.close()

            self.assertNotIn(
                ("가방", "DUP"), load_processed_category_skus(path)
            )

    def test_force_refresh_and_refresh_alias_return_empty_sets(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "stock.xlsx"
            _save_legacy_workbook(path)

            self.assertEqual(load_processed_skus(path, force_refresh=True), set())
            self.assertEqual(load_processed_skus(path, refresh=True), set())
            self.assertEqual(
                load_processed_category_skus(path, force_refresh=True), set()
            )

    def test_category_keys_keep_duplicate_sku_tasks_independent(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "stock.xlsx"
            wb = Workbook()
            first = wb.active
            first.title = "여성"
            first.append(["제품코드", "상품명", "결과", "청담점"])
            first.append(["DUP", "상품", None, "O"])
            second = wb.create_sheet("남성")
            second.append(["제품코드", "상품명", "결과", "청담점"])
            second.append(["DUP", "상품", "오류: 잠시 실패", None])
            wb.save(path)

            self.assertEqual(load_processed_skus(path), {"DUP"})
            self.assertEqual(
                load_processed_category_skus(path), {("여성", "DUP")}
            )

    def test_reordered_headers_are_read_semantically(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "stock.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "주얼리"
            ws.append(["결과", "서울점", "확인 일시", "SKU", "제품명"])
            ws.append(["재고 없음", None, "2026-08-28", "REF-1", "반지"])
            ws.append([None, "O", "2026-08-28", "REF-2", "목걸이"])
            wb.save(path)

            self.assertEqual(
                load_processed_category_skus(path),
                {("주얼리", "REF-1"), ("주얼리", "REF-2")},
            )

    def test_missing_file_has_no_processed_rows(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "missing.xlsx"
            self.assertEqual(load_processed_skus(path), set())
            self.assertEqual(load_processed_category_skus(path), set())

    def test_main_workbook_uses_sheet_name_when_category_cell_is_blank(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "main.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "가방"
            ws.append([
                "번호", "상품명", "레퍼런스", "색상", "소재",
                "카테고리", "가격", "사이즈", "설명", "링크",
            ])
            ws.append([
                1, "상품", "REF", "", "", "", 1, "", "",
                "https://example.com",
            ])
            wb.save(path)

            items = load_skus_from_main_excel(path)

            self.assertEqual(items[0]["category"], "가방")

    def test_main_workbook_uses_valid_source_sheet_for_inventory_category(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "main.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "Men_Bags"
            ws.append([
                "번호", "상품명", "레퍼런스", "색상", "소재",
                "카테고리", "가격", "사이즈", "설명", "링크",
            ])
            ws.append([1, "상품", "REF", "", "", "Men/Bags", 1, "", "", "https://x"])
            wb.save(path)

            items = load_skus_from_main_excel(path)

            self.assertEqual(items[0]["category"], "Men_Bags")
            self.assertEqual(items[0]["product_category"], "Men/Bags")

    def test_unknown_selected_sheet_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "main.xlsx"
            wb = Workbook()
            wb.active.title = "Bags"
            wb.save(path)

            with self.assertRaisesRegex(ValueError, "없는 시트"):
                load_skus_from_main_excel(path, ["Unknown"])

    def test_main_workbook_header_mismatch_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "main.xlsx"
            wb = Workbook()
            wb.active.title = "Bags"
            wb.active.append(["상품명", "레퍼런스"])
            wb.active.append(["Bag", "R1"])
            wb.save(path)

            with self.assertRaises(SchemaMismatchError):
                load_skus_from_main_excel(path, ["Bags"])


class StockExcelSaveTest(unittest.TestCase):
    def test_external_inventory_strings_are_never_saved_as_formulas(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "stock.xlsx"
            save_stock_results(path, [{
                "reference": "=1+1",
                "name": '=HYPERLINK("https://bad.test","click")',
                "category": "가방",
                "stores": ["=MALICIOUS_STORE"],
                "checked_at": "=NOW()",
            }])

            wb = load_workbook(path, data_only=False)
            ws = wb["가방"]
            headers = {cell.value: cell for cell in ws[1]}
            self.assertEqual(ws["A2"].data_type, "s")
            self.assertEqual(ws["B2"].data_type, "s")
            self.assertEqual(headers["=MALICIOUS_STORE"].data_type, "s")
            self.assertEqual(ws.cell(2, headers["확인시각"].column).data_type, "s")
            wb.close()

    def test_crawler_lock_prevents_silent_concurrent_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "stock.xlsx"
            lock_path = path.with_name(f".{path.name}.crawler.lock")

            with advisory_file_lock(lock_path):
                with self.assertRaisesRegex(PermissionError, "다른 재고 작업"):
                    save_stock_results(path, [{
                        "reference": "R1",
                        "name": "One",
                        "category": "Bags",
                        "stores": [],
                    }])

    def test_new_workbook_keeps_legacy_columns_and_appends_checked_time(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "stock.xlsx"
            checked_at = datetime(2026, 8, 28, 13, 14, 15)

            save_stock_results(path, [{
                "reference": "REF-1",
                "name": "Lady Bag",
                "category": "가방",
                "stores": ["본점", "강남점"],
                "checked_at": checked_at,
            }])

            wb = load_workbook(path)
            ws = wb["가방"]
            headers = [cell.value for cell in ws[1]]
            self.assertEqual(headers[:3], ["제품코드", "상품명", "결과"])
            self.assertEqual(headers[3:5], ["강남점", "본점"])
            self.assertEqual(headers[5], "확인시각")
            self.assertEqual(ws.cell(2, 1).value, "REF-1")
            self.assertIsNone(ws.cell(2, 3).value)
            self.assertEqual(ws.cell(2, 4).value, "O")
            self.assertEqual(ws.cell(2, 5).value, "O")
            self.assertEqual(ws.cell(2, 6).value, checked_at)
            wb.close()

    def test_error_summary_is_saved_and_remains_retryable(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "stock.xlsx"
            save_stock_results(path, [{
                "reference": "BAD-1",
                "name": "오류 상품",
                "category": "가방",
                "stores": [],
                "error": "  API\n  gateway   timeout  ",
                "checked_at": "2026-08-28 10:00:00",
            }])

            wb = load_workbook(path)
            ws = wb["가방"]
            self.assertEqual(ws["C2"].value, "오류: API gateway timeout")
            self.assertIn("확인시각", [cell.value for cell in ws[1]])
            wb.close()
            self.assertEqual(load_processed_skus(path), set())

    def test_empty_error_message_is_still_saved_as_retryable_error(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "stock.xlsx"
            save_stock_results(path, [{
                "reference": "BAD-EMPTY",
                "name": "오류 상품",
                "category": "가방",
                "stores": [],
                "error": "",
            }])

            wb = load_workbook(path)
            self.assertEqual(wb["가방"]["C2"].value, "오류: 알 수 없는 오류")
            wb.close()
            self.assertEqual(load_processed_skus(path), set())

    def test_no_stock_is_saved_as_completed(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "stock.xlsx"
            save_stock_results(path, [{
                "reference": "NONE-1",
                "name": "품절 상품",
                "category": "가방",
                "stores": [],
            }])

            self.assertEqual(load_processed_skus(path), {"NONE-1"})

    def test_legacy_store_columns_are_not_moved_or_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "stock.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "가방"
            ws.append(["제품코드", "상품명", "결과", "갤러리아 여성"])
            ws.append(["REF-1", "이전 이름", "오류", None])
            wb.save(path)

            save_stock_results(path, [{
                "reference": "REF-1",
                "name": "새 이름",
                "category": "가방",
                "stores": ["루이 비통 갤러리아 여성"],
            }])

            wb = load_workbook(path)
            ws = wb["가방"]
            headers = [cell.value for cell in ws[1]]
            self.assertEqual(headers[:4], ["제품코드", "상품명", "결과", "갤러리아 여성"])
            self.assertNotIn("루이 비통 갤러리아 여성", headers)
            self.assertEqual(ws["B2"].value, "새 이름")
            self.assertEqual(ws["D2"].value, "O")
            wb.close()

    def test_saving_uses_reordered_headers_instead_of_fixed_columns(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "stock.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "신발"
            ws.append(["상태", "부산점", "SKU", "확인일시", "제품명"])
            ws.append(["오류", None, "SHOE-1", None, "이전 이름"])
            wb.save(path)
            checked_at = datetime(2026, 8, 28, 8, 0, 0)

            save_stock_results(path, [{
                "reference": "SHOE-1",
                "name": "새 이름",
                "category": "신발",
                "stores": ["부산점"],
                "checked_at": checked_at,
            }])

            wb = load_workbook(path)
            ws = wb["신발"]
            self.assertIsNone(ws["A2"].value)
            self.assertEqual(ws["B2"].value, "O")
            self.assertEqual(ws["C2"].value, "SHOE-1")
            self.assertEqual(ws["D2"].value, checked_at)
            self.assertEqual(ws["E2"].value, "새 이름")
            wb.close()

    def test_failed_refresh_clears_stale_store_and_is_not_processed(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "stock.xlsx"
            common = {"reference": "REF-1", "name": "상품", "category": "가방"}
            save_stock_results(path, [{**common, "stores": ["강남점"]}])
            save_stock_results(path, [{**common, "stores": [], "error": "timeout"}])

            wb = load_workbook(path)
            ws = wb["가방"]
            headers = {cell.value: cell.column for cell in ws[1]}
            self.assertIsNone(ws.cell(2, headers["강남점"]).value)
            self.assertTrue(ws.cell(2, headers["결과"]).value.startswith("오류:"))
            wb.close()
            self.assertEqual(load_processed_skus(path), set())

    def test_unknown_manual_column_is_not_erased_as_a_store(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "stock.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "가방"
            ws.append(["제품코드", "상품명", "결과", "강남점", "메모"])
            ws.append(["REF-1", "상품", None, "O", "VIP 고객 요청"])
            wb.save(path)
            wb.close()

            save_stock_results(
                path,
                [{"reference": "REF-1", "name": "상품", "category": "가방", "stores": []}],
            )

            wb = load_workbook(path)
            try:
                self.assertIsNone(wb["가방"]["D2"].value)
                self.assertEqual(wb["가방"]["E2"].value, "VIP 고객 요청")
            finally:
                wb.close()

    def test_product_workbook_signature_is_rejected_without_mutation(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "Brand_stock.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "Bags"
            ws.append(list(SHEET_HEADERS))
            ws.append([1, "원본 상품", "REF-1", "", "", "Bags", 100, "", "", "https://example.test/1"])
            wb.save(path)
            wb.close()
            before = path.read_bytes()

            with self.assertRaisesRegex(ValueError, "상품 원본 Excel"):
                save_stock_results(
                    path,
                    [{"reference": "REF-1", "name": "변경", "category": "Bags", "stores": []}],
                )

            self.assertEqual(path.read_bytes(), before)

    def test_same_sku_is_upserted_independently_per_category(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "stock.xlsx"
            save_stock_results(path, [
                {"reference": "DUP", "name": "여성 상품", "category": "여성", "stores": []},
                {"reference": "DUP", "name": "남성 상품", "category": "남성", "stores": [], "error": "API"},
            ])

            self.assertEqual(load_processed_category_skus(path), {("여성", "DUP")})

    def test_excel_temporary_lock_is_detected_before_writing(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "stock.xlsx"
            lock_path = path.parent / f"~${path.name}"
            lock_path.touch()

            with self.assertRaisesRegex(PermissionError, "엑셀 파일이 열려"):
                save_stock_results(path, [{
                    "reference": "REF", "name": "상품", "category": "가방", "stores": []
                }])
            self.assertFalse(path.exists())

    def test_atomic_replace_is_used_and_leaves_no_temp_file(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "stock.xlsx"
            real_replace = os.replace
            with patch("utils.stock_excel.os.replace", wraps=real_replace) as replace:
                save_stock_results(path, [{
                    "reference": "REF", "name": "상품", "category": "가방", "stores": []
                }])

            self.assertEqual(replace.call_count, 1)
            source, destination = replace.call_args.args
            self.assertEqual(Path(destination), path)
            self.assertNotEqual(Path(source), path)
            self.assertEqual(list(path.parent.glob(".stock.*.tmp.xlsx")), [])

    def test_replace_failure_preserves_existing_workbook_and_cleans_temp(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "stock.xlsx"
            _save_legacy_workbook(path)
            original_bytes = path.read_bytes()

            with patch("utils.stock_excel.os.replace", side_effect=PermissionError("locked")):
                with self.assertRaisesRegex(PermissionError, "엑셀 파일이 열려"):
                    save_stock_results(path, [{
                        "reference": "NEW", "name": "상품", "category": "가방", "stores": []
                    }])

            self.assertEqual(path.read_bytes(), original_bytes)
            self.assertEqual(list(path.parent.glob(".stock.*.tmp.xlsx")), [])


if __name__ == "__main__":
    unittest.main()
