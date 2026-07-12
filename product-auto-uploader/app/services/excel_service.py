from __future__ import annotations

import logging
from pathlib import Path
from typing import List, Optional

import openpyxl

from app.models import ProductInput

logger = logging.getLogger(__name__)

COLUMN_MAP = {
    "상품명": "product_name",
    "레퍼런스": "product_code",
    "색상": "color",
    "소재": "material",
    "카테고리": "category",
    "가격": "price",
    "사이즈": "size",
    "설명": "description",
}


def brand_name_from_path(excel_path: Path) -> str:
    return excel_path.stem


def load_products_from_excel(excel_path: Path) -> List[ProductInput]:
    brand_name = brand_name_from_path(excel_path)
    wb = openpyxl.load_workbook(excel_path, read_only=True, data_only=True)
    ws = wb.active
    headers = [cell.value for cell in next(ws.iter_rows(min_row=1, max_row=1))]

    products: List[ProductInput] = []
    skipped: List[tuple] = []
    for row_num, row_values in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        row = dict(zip(headers, row_values))
        try:
            product = _row_to_product(row, brand_name)
        except Exception as exc:
            skipped.append((row_num, str(exc)))
            continue
        if product is not None:
            products.append(product)

    wb.close()

    if skipped:
        logger.warning("엑셀 %d개 행이 유효성 검증 실패로 제외됨:", len(skipped))
        for row_num, reason in skipped:
            logger.warning("  행 %d: %s", row_num, reason)
    logger.info("엑셀 로드 완료: 상품 %d건 / 제외 %d건", len(products), len(skipped))
    return products


def _row_to_product(row: dict, brand_name: str) -> Optional[ProductInput]:
    kwargs: dict = {"brand_name": brand_name}
    for excel_col, field in COLUMN_MAP.items():
        val = row.get(excel_col)
        if val is not None and str(val).strip():
            kwargs[field] = val

    if not kwargs.get("product_code") and not kwargs.get("product_name"):
        return None

    return ProductInput(**kwargs)
