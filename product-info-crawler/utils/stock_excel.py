from pathlib import Path
from typing import Optional

STOCK_SHEET_NAME = "재고"
_SKU_COL = 1
_NAME_COL = 2
_CATEGORY_COL = 3
_STORE_START_COL = 4


def get_stock_excel_path(main_excel_path: Path) -> Path:
    """브랜드.xlsx → 브랜드_stock.xlsx (같은 폴더)"""
    return main_excel_path.parent / f"{main_excel_path.stem}_stock.xlsx"


def load_skus_from_main_excel(
    main_excel_path: Path,
    sheet_names: Optional[list[str]] = None,
) -> list[dict]:
    """
    메인 엑셀에서 (reference, name, category) 목록을 읽어 반환.
    sheet_names=None 이면 전체 시트.
    """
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
                })

    wb.close()
    return items


def _get_or_create_sheet(wb):
    if STOCK_SHEET_NAME in wb.sheetnames:
        return wb[STOCK_SHEET_NAME]
    # 기본 빈 시트 재활용
    if (
        len(wb.sheetnames) == 1
        and wb.active.max_row == 1
        and wb.active["A1"].value is None
    ):
        ws = wb.active
        ws.title = STOCK_SHEET_NAME
        return ws
    return wb.create_sheet(STOCK_SHEET_NAME)


def _write_fixed_headers(ws) -> None:
    ws.cell(1, _SKU_COL).value = "제품코드"
    ws.cell(1, _NAME_COL).value = "상품명"
    ws.cell(1, _CATEGORY_COL).value = "카테고리"


def _read_sheet_index(ws) -> tuple[dict[str, int], dict[str, int]]:
    """
    Returns:
        sku_to_row   : {sku: row_number}
        store_to_col : {store_name: col_number}
    """
    store_to_col: dict[str, int] = {}
    for cell in ws[1]:
        if cell.column >= _STORE_START_COL and cell.value:
            store_to_col[str(cell.value)] = cell.column

    sku_to_row: dict[str, int] = {}
    for (cell,) in ws.iter_rows(min_row=2, min_col=_SKU_COL, max_col=_SKU_COL):
        if cell.value:
            sku_to_row[str(cell.value)] = cell.row

    return sku_to_row, store_to_col


def save_stock_results(stock_path: Path, results: list[dict]) -> None:
    """
    results 형식: [{"reference": str, "name": str, "category": str, "stores": list[str]}]

    - stock_path 없으면 신규 생성
    - 있으면 기존 데이터 유지하며 업데이트
    - 행(SKU)·열(매장)은 동적으로 추가됨
    """
    from openpyxl import Workbook, load_workbook

    lock_path = stock_path.parent / f".~${stock_path.name}"
    if lock_path.exists():
        raise PermissionError(
            f"엑셀 파일이 열려 있습니다. 닫은 후 다시 시도하세요: {stock_path.name}"
        )

    if stock_path.exists():
        wb = load_workbook(stock_path)
        ws = _get_or_create_sheet(wb)
        if ws.cell(1, _SKU_COL).value != "제품코드":
            _write_fixed_headers(ws)
    else:
        wb = Workbook()
        ws = wb.active
        ws.title = STOCK_SHEET_NAME
        _write_fixed_headers(ws)

    sku_to_row, store_to_col = _read_sheet_index(ws)

    for item in results:
        sku = item["reference"]
        stores_with_stock: set[str] = set(item.get("stores") or [])

        # SKU 행 확보
        if sku not in sku_to_row:
            row_num = ws.max_row + 1
            ws.cell(row_num, _SKU_COL).value = sku
            ws.cell(row_num, _NAME_COL).value = item.get("name", "")
            ws.cell(row_num, _CATEGORY_COL).value = item.get("category", "")
            sku_to_row[sku] = row_num

        row_num = sku_to_row[sku]

        # 새 매장 열 확보
        for store in stores_with_stock:
            if store not in store_to_col:
                next_col = max(store_to_col.values(), default=_STORE_START_COL - 1) + 1
                ws.cell(1, next_col).value = store
                store_to_col[store] = next_col

        # 해당 행의 모든 매장 열 갱신 (재고 있으면 "O", 없으면 빈 칸)
        for store, col in store_to_col.items():
            ws.cell(row_num, col).value = "O" if store in stores_with_stock else None

    try:
        wb.save(stock_path)
    except PermissionError:
        raise PermissionError(
            f"엑셀 파일이 열려 있습니다. 닫은 후 다시 시도하세요: {stock_path.name}"
        )
