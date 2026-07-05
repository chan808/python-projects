from collections import defaultdict
from pathlib import Path
from typing import Optional

# ── 카테고리별 시트 (코드로 생성·관리) ─────────────────────────────────────────
# 시트명 = 카테고리명 (메인 엑셀 시트명과 동일)
_R_SKU_COL = 1        # A: 제품코드
_R_NAME_COL = 2       # B: 상품명
_R_STATUS_COL = 3     # C: 결과 → 재고없음 / 오류 / 빈칸
_R_STORE_START_COL = 4  # D~: 매장명


# ── 공통 유틸 ────────────────────────────────────────────────────────────────

def get_stock_excel_path(main_excel_path: Path) -> Path:
    """브랜드.xlsx → 브랜드_stock.xlsx (같은 폴더)"""
    return main_excel_path.parent / f"{main_excel_path.stem}_stock.xlsx"


def load_processed_skus(stock_path: Path) -> set[str]:
    """stock 파일에서 결과가 이미 기록된 SKU 집합을 반환 (재시작 시 건너뛰기용).
    결과(C열)가 있거나 매장 O 표시(D열~)가 하나라도 있으면 처리 완료로 간주합니다."""
    if not stock_path.exists():
        return set()
    from openpyxl import load_workbook
    wb = load_workbook(stock_path, read_only=True)
    processed: set[str] = set()
    for ws in wb.worksheets:
        for row in ws.iter_rows(min_row=2, values_only=True):
            sku = str(row[0] or "").strip()          # A: 제품코드
            status = str(row[2] or "").strip()        # C: 결과
            has_store = any(v == "O" for v in (row[3:] or []))  # D~: 매장
            if sku and (status or has_store):
                processed.add(sku)
    wb.close()
    return processed


def load_skus_from_main_excel(
    main_excel_path: Path,
    sheet_names: Optional[list[str]] = None,
) -> list[dict]:
    """메인 엑셀에서 (reference, name, category, url) 목록을 읽어 반환."""
    from openpyxl import load_workbook

    wb = load_workbook(main_excel_path, read_only=True)
    items: list[dict] = []
    sheets = sheet_names if sheet_names is not None else wb.sheetnames

    for sheet in sheets:
        if sheet not in wb.sheetnames:
            continue
        for row in wb[sheet].iter_rows(min_row=2, values_only=True):
            ref = str(row[2] or "").strip()
            if ref:
                items.append({
                    "reference": ref,
                    "name": str(row[1] or "").strip(),
                    "category": str(row[5] or "").strip(),
                    "url": str(row[9] or "").strip(),
                })

    wb.close()
    return items


def _read_store_cols(ws, start_col: int) -> dict[str, int]:
    """1행에서 start_col 이후 열의 {매장명: 열번호} 반환."""
    store_to_col: dict[str, int] = {}
    for cell in ws[1]:
        if cell.column >= start_col and cell.value:
            store_to_col[str(cell.value).strip()] = cell.column
    return store_to_col


def _read_sku_index(ws, col: int) -> dict[str, int]:
    """{sku: 행번호} 인덱스를 col 열 기준으로 읽어 반환."""
    sku_to_row: dict[str, int] = {}
    for (cell,) in ws.iter_rows(min_row=2, min_col=col, max_col=col):
        if cell.value:
            sku_to_row[str(cell.value).strip()] = cell.row
    return sku_to_row


def _match_api_stores(api_stores: set[str], store_to_col: dict[str, int]) -> set[str]:
    """
    API 반환 매장명(브랜드 접두사 포함 가능)을 시트 열 헤더에 매칭.
    예) "루이 비통 갤러리아 여성" → "갤러리아 여성" (endswith 방식)
    """
    matched: set[str] = set()
    for col_name in store_to_col:
        for api_name in api_stores:
            if api_name == col_name or api_name.endswith(col_name):
                matched.add(col_name)
                break
    return matched


# ── 카테고리별 시트 초기화 ───────────────────────────────────────────────────

def _get_or_create_report_sheet(wb, sheet_name: str, new_stores: list[str]):
    """카테고리 시트를 가져오거나 생성. 기존 시트에 없는 매장 열은 끝에 추가."""
    if sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        if ws.cell(1, _R_SKU_COL).value != "제품코드":
            _write_report_headers(ws, new_stores)
        else:
            existing = _read_store_cols(ws, _R_STORE_START_COL)
            next_col = max(existing.values(), default=_R_STORE_START_COL - 1) + 1
            for store in new_stores:
                if store not in existing:
                    ws.cell(1, next_col).value = store
                    next_col += 1
        return ws

    ws = wb.create_sheet(sheet_name)
    _write_report_headers(ws, new_stores)
    return ws


def _write_report_headers(ws, ordered_stores: list[str]) -> None:
    ws.cell(1, _R_SKU_COL).value = "제품코드"
    ws.cell(1, _R_NAME_COL).value = "상품명"
    ws.cell(1, _R_STATUS_COL).value = "결과"
    for i, store_name in enumerate(ordered_stores):
        ws.cell(1, _R_STORE_START_COL + i).value = store_name


# ── 메인 저장 함수 ───────────────────────────────────────────────────────────

def save_stock_results(stock_path: Path, results: list[dict]) -> None:
    """
    results 형식:
        {"reference": str, "name": str, "category": str,
         "stores": list[str], "error"?: str}

    카테고리별 시트 (시트명 = 카테고리명):
        - A열: 제품코드, B열: 상품명, C열: 결과, D~: 매장명 (O 표시)

    파일이 없으면 자동 생성합니다.
    """
    from openpyxl import Workbook, load_workbook

    lock_path = stock_path.parent / f".~${stock_path.name}"
    if lock_path.exists():
        raise PermissionError(
            f"엑셀 파일이 열려 있습니다. 닫은 후 다시 시도하세요: {stock_path.name}"
        )

    wb = load_workbook(stock_path) if stock_path.exists() else Workbook()

    # 이번 run의 모든 매장명 수집 (정렬)
    all_stores: set[str] = set()
    for item in results:
        all_stores.update(item.get("stores") or [])
    new_stores = sorted(all_stores)

    # 카테고리별 그룹화
    by_category: dict[str, list[dict]] = defaultdict(list)
    for item in results:
        by_category[item.get("category") or "기타"].append(item)

    # 카테고리별 시트 준비 (시트 생성 or 열 병합 후 store_to_col 확정)
    category_sheet_cache: dict[str, tuple] = {}
    for category in by_category:
        ws = _get_or_create_report_sheet(wb, category, new_stores)
        store_to_col = _read_store_cols(ws, _R_STORE_START_COL)
        category_sheet_cache[category] = (ws, _read_sku_index(ws, _R_SKU_COL), store_to_col)

    # 데이터 기록
    for item in results:
        sku = item["reference"]
        stores_with_stock: set[str] = set(item.get("stores") or [])
        has_error = bool(item.get("error"))
        category = item.get("category") or "기타"

        ws_report, report_sku_to_row, store_to_col = category_sheet_cache[category]
        matched = _match_api_stores(stores_with_stock, store_to_col)

        if sku not in report_sku_to_row:
            row_num = ws_report.max_row + 1
            ws_report.cell(row_num, _R_SKU_COL).value = sku
            ws_report.cell(row_num, _R_NAME_COL).value = item.get("name", "")
            report_sku_to_row[sku] = row_num
        r = report_sku_to_row[sku]
        ws_report.cell(r, _R_STATUS_COL).value = (
            "오류" if has_error else "재고없음" if not stores_with_stock else None
        )
        for name, col in store_to_col.items():
            ws_report.cell(r, col).value = "O" if name in matched else None

    # 새 Workbook의 기본 빈 시트 제거
    if "Sheet" in wb.sheetnames and len(wb.sheetnames) > 1:
        del wb["Sheet"]

    try:
        wb.save(stock_path)
    except PermissionError:
        raise PermissionError(
            f"엑셀 파일이 열려 있습니다. 닫은 후 다시 시도하세요: {stock_path.name}"
        )
