"""Excel persistence for the inventory-check workflow.

The inventory workbook is intentionally human editable. Consequently this
module identifies columns by their headers instead of relying on a permanent
column number. Files produced by older versions (A=제품코드, B=상품명,
C=결과, D~=매장) remain supported.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from io import BytesIO
import os
from pathlib import Path
import re
import tempfile
from typing import Optional

from crawler_core.locks import LockUnavailableError, advisory_file_lock
from crawler_core.schema import SHEET_HEADERS, validate_headers
from utils.lv_catalog import official_store_url, product_reference

_SKU_HEADER = "제품코드"
_NAME_HEADER = "상품명"
_STATUS_HEADER = "결과"
_CHECKED_AT_HEADER = "확인시각"

_HEADER_ALIASES = {
    "sku": {_SKU_HEADER, "상품코드", "레퍼런스", "reference", "sku"},
    "name": {_NAME_HEADER, "제품명", "name"},
    "status": {_STATUS_HEADER, "상태", "status"},
    "checked_at": {_CHECKED_AT_HEADER, "확인일시", "조회시각", "checkedat"},
}

_NO_STOCK_STATUSES = {"재고없음", "재고 없음", "품절", "outofstock"}
_SUCCESS_STATUSES = {"성공", "완료", "재고있음", "재고 있음", "success", "done"}
_ERROR_PREFIXES = ("오류", "실패", "error", "failed")
_STOCK_MARKERS = {"o", "○", "◯", "y", "yes", "true", "1"}
_ERROR_SUMMARY_LIMIT = 500


# ── 공통 유틸 ────────────────────────────────────────────────────────────────

def get_stock_excel_path(main_excel_path: Path) -> Path:
    """브랜드.xlsx → 브랜드_stock.xlsx (같은 폴더)."""
    return main_excel_path.parent / f"{main_excel_path.stem}_stock.xlsx"


def _normalize_header(value: object) -> str:
    """Normalise a header without changing human-readable workbook values."""
    return re.sub(r"[\s_-]+", "", str(value or "")).casefold()


def _normalized_aliases(field: str) -> set[str]:
    return {_normalize_header(value) for value in _HEADER_ALIASES[field]}


def _header_columns(ws) -> dict[str, int]:
    """Return semantic field columns found in row 1."""
    result: dict[str, int] = {}
    alias_map = {field: _normalized_aliases(field) for field in _HEADER_ALIASES}
    for column, cell in enumerate(ws[1], start=1):
        normalized = _normalize_header(cell.value)
        if not normalized:
            continue
        for field, aliases in alias_map.items():
            if field not in result and normalized in aliases:
                result[field] = column
                break
    return result


def _known_header_values() -> set[str]:
    return {
        normalized
        for field in _HEADER_ALIASES
        for normalized in _normalized_aliases(field)
    }


def _read_store_cols(ws, start_col: int = 1) -> dict[str, int]:
    """Return ``{store name: column}`` from non-metadata headers.

    ``start_col`` is retained for compatibility with the previous private
    helper. Internal callers use the default so reordered columns work too.
    """
    known_headers = _known_header_values()
    store_to_col: dict[str, int] = {}
    for column, cell in enumerate(ws[1], start=1):
        if column < start_col or not cell.value:
            continue
        name = str(cell.value).strip()
        if _normalize_header(name) not in known_headers:
            store_to_col[name] = column
    return store_to_col


def _read_sku_index(ws, col: int) -> dict[str, int]:
    """{sku: 행번호} 인덱스를 col 열 기준으로 읽어 반환."""
    sku_to_row: dict[str, int] = {}
    for (cell,) in ws.iter_rows(min_row=2, min_col=col, max_col=col):
        if cell.value is not None and str(cell.value).strip():
            sku_to_row[str(cell.value).strip()] = cell.row
    return sku_to_row


def _is_stock_marker(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().casefold() in _STOCK_MARKERS


def _is_error_status(status: object) -> bool:
    normalized = str(status or "").strip().casefold()
    return any(prefix in normalized for prefix in _ERROR_PREFIXES)


def _is_completed_result(status: object, has_store: bool) -> bool:
    """Only a successful result or an explicit no-stock result is resumable."""
    normalized = str(status or "").strip().casefold()
    compact = _normalize_header(normalized)
    if _is_error_status(normalized):
        # An old successful row may still contain O markers after a failed
        # refresh. The error always wins so it is retried on the next run.
        return False
    return has_store or compact in _NO_STOCK_STATUSES or compact in _SUCCESS_STATUSES


def _resolve_refresh(force_refresh: bool, refresh: Optional[bool]) -> bool:
    """Support both an explicit UX name and a concise programmatic alias."""
    return force_refresh if refresh is None else bool(refresh)


def _load_processed_category_skus(stock_path: Path) -> set[tuple[str, str]]:
    from openpyxl import load_workbook

    if not stock_path.exists():
        return set()

    try:
        wb = load_workbook(stock_path, read_only=True, data_only=True)
    except PermissionError as exc:
        raise PermissionError(
            f"엑셀 파일이 열려 있습니다. 닫은 후 다시 시도하세요: {stock_path.name}"
        ) from exc

    processed: set[tuple[str, str]] = set()
    try:
        for ws in wb.worksheets:
            columns = _header_columns(ws)
            sku_col = columns.get("sku")
            if sku_col is None:
                continue
            status_col = columns.get("status")
            store_cols = tuple(_read_store_cols(ws).values())
            latest_result_by_sku: dict[str, bool] = {}
            for row_num in range(2, ws.max_row + 1):
                sku = str(ws.cell(row_num, sku_col).value or "").strip()
                if not sku:
                    continue
                status = ws.cell(row_num, status_col).value if status_col else None
                has_store = any(
                    _is_stock_marker(ws.cell(row_num, col).value)
                    for col in store_cols
                )
                # The saver updates the last duplicate SKU row. Resume must use
                # that same canonical row, otherwise an older success can hide
                # a newer retryable error forever.
                latest_result_by_sku[sku] = _is_completed_result(status, has_store)
            for sku, is_completed in latest_result_by_sku.items():
                if is_completed:
                    processed.add((ws.title.strip(), sku))
    finally:
        wb.close()
    return processed


def load_processed_category_skus(
    stock_path: Path,
    *,
    force_refresh: bool = False,
    refresh: Optional[bool] = None,
) -> set[tuple[str, str]]:
    """Return completed ``(category, SKU)`` keys for precise resume.

    Error rows are deliberately excluded. Pass ``force_refresh=True`` (or
    ``refresh=True``) to ignore every previous result and perform a full run.
    Category is the inventory worksheet name because each worksheet represents
    one category.
    """
    if _resolve_refresh(force_refresh, refresh):
        return set()
    return _load_processed_category_skus(stock_path)


def load_processed_skus(
    stock_path: Path,
    *,
    force_refresh: bool = False,
    refresh: Optional[bool] = None,
) -> set[str]:
    """Return completed SKUs across all category sheets.

    This is the backward-compatible API used by the current UI. New code
    should use :func:`load_processed_category_skus`, otherwise the same SKU in
    two categories is considered complete after either category succeeds.
    Error rows never count as complete.
    """
    if _resolve_refresh(force_refresh, refresh):
        return set()
    return {sku for _category, sku in _load_processed_category_skus(stock_path)}


def load_skus_from_main_excel(
    main_excel_path: Path,
    sheet_names: Optional[list[str]] = None,
    *, brand_id: str = "",
) -> list[dict]:
    """메인 엑셀에서 (reference, name, category, url) 목록을 읽어 반환."""
    from openpyxl import load_workbook

    wb = load_workbook(main_excel_path, read_only=True, data_only=True)
    items: list[dict] = []
    sheets = sheet_names if sheet_names is not None else wb.sheetnames

    try:
        missing_sheets = [sheet for sheet in sheets if sheet not in wb.sheetnames]
        if missing_sheets:
            raise ValueError(
                "상품 Excel에 없는 시트입니다: " + ", ".join(missing_sheets)
            )
        for sheet in sheets:
            worksheet = wb[sheet]
            headers = [cell.value for cell in worksheet[1]]
            validate_headers(headers, location=sheet)
            column_index = {
                header: index for index, header in enumerate(SHEET_HEADERS)
            }
            for row in worksheet.iter_rows(min_row=2, values_only=True):
                ref = str(row[column_index["레퍼런스"]] or "").strip()
                url = str(row[column_index["링크"]] or "").strip()
                if not ref and brand_id == "lv":
                    ref = product_reference(url)
                if ref:
                    raw_category = str(row[column_index["카테고리"]] or "").strip()
                    items.append({
                        "reference": ref,
                        "name": str(row[column_index["상품명"]] or "").strip(),
                        # Inventory sheets mirror the *actual source worksheet*
                        # title. A raw category such as ``Men/Bags`` is valid in
                        # a cell but invalid as an Excel worksheet title.
                        "category": sheet,
                        "product_category": raw_category or sheet,
                        "url": url,
                    })
    finally:
        wb.close()
    return items


def lv_inventory_checklist(tasks: list[dict]) -> bytes:
    """Create a new offline workbook for checking the selected items by hand."""
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    if not tasks:
        raise ValueError("조사표에 담을 상품이 없습니다.")
    book = Workbook()
    book.remove(book.active)
    try:
        for task in tasks:
            category = task["category"]
            if category not in book.sheetnames:
                sheet = book.create_sheet(category)
                sheet.append(["품번", "상품명", "공식 상품 페이지", "확인 매장", "재고 상태", "확인 시각"])
                sheet.freeze_panes = "C2"
                for i, width in enumerate((16, 40, 30, 26, 16, 22), 1):
                    sheet.column_dimensions[get_column_letter(i)].width = width
                    sheet.cell(1, i).font = Font(bold=True)
            sheet = book[category]
            row = sheet.max_row + 1
            _set_literal_cell(sheet.cell(row, 1), task["reference"])
            _set_literal_cell(sheet.cell(row, 2), task["name"])
            if official_store_url(task["url"]):
                cell = sheet.cell(row, 3, "공식 상품 페이지 열기")
                cell.hyperlink = task["url"]
                cell.style = "Hyperlink"
            sheet.cell(row, 5, "미조회")
        for sheet in book:
            sheet.auto_filter.ref = sheet.dimensions
        output = BytesIO()
        book.save(output)
        return output.getvalue()
    finally:
        book.close()


def _match_api_stores(api_stores: set[str], store_to_col: dict[str, int]) -> set[str]:
    """Match API store names to editable workbook headers.

    Brand-prefixed API names are compatible with a shorter user-maintained
    header, e.g. ``루이 비통 갤러리아 여성`` → ``갤러리아 여성``.
    """
    matched: set[str] = set()
    for api_name in api_stores:
        if api_name in store_to_col:
            matched.add(api_name)
            continue
        candidates = [
            col_name
            for col_name in store_to_col
            if _store_names_match(api_name, col_name)
        ]
        if candidates:
            # Avoid marking both "여성" and "갤러리아 여성" for one API store.
            matched.add(max(candidates, key=len))
    return matched


# ── 카테고리별 시트 초기화 ───────────────────────────────────────────────────

def _next_empty_header_col(ws) -> int:
    return max((cell.column for cell in ws[1] if cell.value), default=0) + 1


def _set_literal_cell(cell, value: object) -> None:
    """Write external strings as literal text, never executable formulas."""

    cell.value = value
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
        cell.data_type = "s"


def _ensure_header(ws, field: str, value: str) -> int:
    existing = _header_columns(ws).get(field)
    if existing is not None:
        return existing
    col = _next_empty_header_col(ws)
    _set_literal_cell(ws.cell(1, col), value)
    return col


def _store_names_match(left: str, right: str) -> bool:
    return left == right or left.endswith(right) or right.endswith(left)


def _ensure_report_layout(ws, new_stores: list[str]) -> dict[str, int]:
    """Add missing headers without overwriting or moving existing columns."""
    if not any(cell.value for cell in ws[1]):
        # Preserve the original A/B/C contract for newly created workbooks.
        ws.cell(1, 1).value = _SKU_HEADER
        ws.cell(1, 2).value = _NAME_HEADER
        ws.cell(1, 3).value = _STATUS_HEADER
    else:
        _ensure_header(ws, "sku", _SKU_HEADER)
        _ensure_header(ws, "name", _NAME_HEADER)
        _ensure_header(ws, "status", _STATUS_HEADER)

    existing_stores = _read_store_cols(ws)
    for store in new_stores:
        clean_store = str(store or "").strip()
        if not clean_store:
            continue
        if any(_store_names_match(clean_store, existing) for existing in existing_stores):
            continue
        col = _next_empty_header_col(ws)
        _set_literal_cell(ws.cell(1, col), clean_store)
        existing_stores[clean_store] = col

    # Appending (never inserting) keeps every legacy store column stable.
    _ensure_header(ws, "checked_at", _CHECKED_AT_HEADER)
    return _header_columns(ws)


def _get_or_create_report_sheet(wb, sheet_name: str, new_stores: list[str]):
    """카테고리 시트를 가져오거나 생성하고 필요한 헤더만 추가."""
    if sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
    elif (
        len(wb.sheetnames) == 1
        and wb.active.title == "Sheet"
        and not any(cell.value for cell in wb.active[1])
    ):
        ws = wb.active
        ws.title = sheet_name
    else:
        ws = wb.create_sheet(sheet_name)
    _ensure_report_layout(ws, new_stores)
    return ws


def _write_report_headers(ws, ordered_stores: list[str]) -> None:
    """Backward-compatible helper: ensure rather than destructively rewrite."""
    _ensure_report_layout(ws, ordered_stores)


def _summarize_error(error: object) -> str:
    text = re.sub(r"\s+", " ", str(error or "")).strip()
    if not text:
        return "알 수 없는 오류"
    if len(text) > _ERROR_SUMMARY_LIMIT:
        return text[: _ERROR_SUMMARY_LIMIT - 1].rstrip() + "…"
    return text


def _checked_at_value(item: dict) -> object:
    explicit = item.get("checked_at")
    if explicit is not None:
        if isinstance(explicit, datetime) and explicit.tzinfo is not None:
            # Excel stores wall-clock datetimes without timezone metadata.
            return explicit.astimezone().replace(tzinfo=None)
        return explicit
    return datetime.now().replace(microsecond=0)


def _excel_lock_paths(stock_path: Path) -> tuple[Path, ...]:
    # Excel uses ~$name.xlsx. The second form covers workbooks made by the old
    # application check; the third is LibreOffice's lock convention.
    return (
        stock_path.parent / f"~${stock_path.name}",
        stock_path.parent / f".~${stock_path.name}",
        stock_path.parent / f".~lock.{stock_path.name}#",
    )


def _raise_if_excel_locked(stock_path: Path) -> None:
    if any(path.exists() for path in _excel_lock_paths(stock_path)):
        raise PermissionError(
            f"엑셀 파일이 열려 있습니다. 닫은 후 다시 시도하세요: {stock_path.name}"
        )


def _atomic_save_workbook(wb, stock_path: Path) -> None:
    """Save beside the destination and atomically replace it when complete."""
    stock_path.parent.mkdir(parents=True, exist_ok=True)
    fd, raw_temp_path = tempfile.mkstemp(
        prefix=f".{stock_path.stem}.",
        suffix=".tmp.xlsx",
        dir=stock_path.parent,
    )
    os.close(fd)
    temp_path = Path(raw_temp_path)
    try:
        wb.save(temp_path)
        wb.close()
        _raise_if_excel_locked(stock_path)
        os.replace(temp_path, stock_path)
    except PermissionError as exc:
        raise PermissionError(
            f"엑셀 파일이 열려 있습니다. 닫은 후 다시 시도하세요: {stock_path.name}"
        ) from exc
    finally:
        try:
            wb.close()
        finally:
            temp_path.unlink(missing_ok=True)


# ── 메인 저장 함수 ───────────────────────────────────────────────────────────

def save_stock_results(stock_path: Path, results: list[dict]) -> None:
    """Upsert inventory results into category worksheets.

    Each result contains ``reference``, ``name``, ``category``, ``stores`` and
    optionally ``error`` / ``checked_at``. Successful store checks and explicit
    no-stock checks are resumable; an error is stored as ``오류: <summary>`` and
    remains eligible for the next run.

    Existing A/B/C/D~ workbooks are migrated non-destructively. ``확인시각`` is
    appended so no existing store column moves. The destination is replaced
    only after a complete temporary workbook has been written.
    """
    stock_path = Path(stock_path)
    lock_path = stock_path.with_name(f".{stock_path.name}.crawler.lock")
    try:
        with advisory_file_lock(lock_path):
            _save_stock_results_unlocked(stock_path, results)
    except LockUnavailableError as exc:
        raise PermissionError(
            f"다른 재고 작업이 같은 파일을 저장 중입니다: {stock_path.name}"
        ) from exc


def _save_stock_results_unlocked(stock_path: Path, results: list[dict]) -> None:
    from openpyxl import Workbook, load_workbook

    _raise_if_excel_locked(stock_path)
    try:
        wb = load_workbook(stock_path) if stock_path.exists() else Workbook()
    except PermissionError as exc:
        raise PermissionError(
            f"엑셀 파일이 열려 있습니다. 닫은 후 다시 시도하세요: {stock_path.name}"
        ) from exc

    for worksheet in wb.worksheets:
        headers = tuple(
            worksheet.cell(1, column).value
            for column in range(1, len(SHEET_HEADERS) + 1)
        )
        if headers == SHEET_HEADERS:
            wb.close()
            raise ValueError(
                "재고 저장 대상이 상품 원본 Excel 형식입니다. 파일명 충돌 또는 "
                f"잘못된 경로일 수 있어 변경하지 않았습니다: {stock_path.name}"
            )

    all_stores = sorted({
        str(store).strip()
        for item in results
        for store in (item.get("stores") or [])
        if str(store).strip()
    })

    by_category: dict[str, list[dict]] = defaultdict(list)
    for item in results:
        category = str(item.get("category") or "").strip() or "기타"
        by_category[category].append(item)

    category_sheet_cache: dict[str, tuple] = {}
    for category in by_category:
        ws = _get_or_create_report_sheet(wb, category, all_stores)
        columns = _header_columns(ws)
        sku_col = columns["sku"]
        category_sheet_cache[category] = (
            ws,
            columns,
            _read_sku_index(ws, sku_col),
            _read_store_cols(ws),
        )

    for item in results:
        sku = str(item["reference"]).strip()
        if not sku:
            continue
        category = str(item.get("category") or "").strip() or "기타"
        stores_with_stock = {
            str(store).strip() for store in (item.get("stores") or []) if str(store).strip()
        }
        # Presence matters: some exceptions stringify to an empty string, which
        # must still remain retryable rather than becoming a no-stock success.
        has_error = "error" in item and item.get("error") is not None

        ws, columns, sku_to_row, store_to_col = category_sheet_cache[category]
        matched = _match_api_stores(stores_with_stock, store_to_col)
        if sku not in sku_to_row:
            row_num = ws.max_row + 1
            _set_literal_cell(ws.cell(row_num, columns["sku"]), sku)
            sku_to_row[sku] = row_num
        row_num = sku_to_row[sku]

        _set_literal_cell(
            ws.cell(row_num, columns["name"]), str(item.get("name") or "")
        )
        if has_error:
            status = f"오류: {_summarize_error(item.get('error'))}"
        elif stores_with_stock:
            status = None
        else:
            status = "재고없음"
        _set_literal_cell(ws.cell(row_num, columns["status"]), status)

        # Clear stale markers on every attempt. A failed refresh must not
        # present old stock as current, and its error status remains retryable.
        for name, col in store_to_col.items():
            cell = ws.cell(row_num, col)
            current_value = cell.value
            if (
                not has_error
                and name in matched
                and (current_value is None or _is_stock_marker(current_value))
            ):
                cell.value = "O"
            elif _is_stock_marker(current_value):
                cell.value = None

        checked_cell = ws.cell(row_num, columns["checked_at"])
        _set_literal_cell(checked_cell, _checked_at_value(item))
        if isinstance(checked_cell.value, datetime):
            checked_cell.number_format = "yyyy-mm-dd hh:mm:ss"

    try:
        _atomic_save_workbook(wb, stock_path)
    except Exception:
        wb.close()
        raise
