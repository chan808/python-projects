"""The single product export schema shared by Excel and Google Sheets."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, List, Sequence, Tuple

from .models import ProductInput, ProductRecord, SchemaMismatchError


@dataclass(frozen=True)
class ColumnSpec:
    """One exported column.

    ``generated`` columns are produced by the store and are not read from a
    ``ProductRecord``.
    """

    key: str
    header: str
    generated: bool = False

    def value_for(self, product: ProductRecord, row_number: int) -> Any:
        if self.generated:
            return row_number
        value = product.get(self.key, "")
        return "" if value is None else value


COLUMN_SPECS: Tuple[ColumnSpec, ...] = (
    ColumnSpec("number", "번호", generated=True),
    ColumnSpec("name", "상품명"),
    ColumnSpec("reference", "레퍼런스"),
    ColumnSpec("colors", "색상"),
    ColumnSpec("material", "소재"),
    ColumnSpec("category", "카테고리"),
    ColumnSpec("price", "가격"),
    ColumnSpec("sizes", "사이즈"),
    ColumnSpec("description", "설명"),
    ColumnSpec("url", "링크"),
)

SHEET_HEADERS: Tuple[str, ...] = tuple(spec.header for spec in COLUMN_SPECS)
HEADER_TO_SPEC = {spec.header: spec for spec in COLUMN_SPECS}


def _normalized_headers(values: Iterable[Any]) -> Tuple[str, ...]:
    normalized = ["" if value is None else str(value) for value in values]
    while normalized and normalized[-1] == "":
        normalized.pop()
    return tuple(normalized)


def validate_headers(actual: Iterable[Any], *, location: str = "") -> Tuple[str, ...]:
    """Validate an existing sheet without mutating it.

    Empty trailing cells are ignored, but column names and their order must match
    exactly.  This intentionally fails closed: callers may never repair an
    unfamiliar sheet by deleting its rows.
    """

    normalized = _normalized_headers(actual)
    if normalized != SHEET_HEADERS:
        raise SchemaMismatchError(SHEET_HEADERS, normalized, location=location)
    return normalized


def product_to_row(product: ProductInput, row_number: int) -> List[Any]:
    record = ProductRecord.from_mapping(product)
    return [spec.value_for(record, row_number) for spec in COLUMN_SPECS]


def row_to_product(headers: Sequence[Any], row: Sequence[Any]) -> ProductRecord:
    """Read a product by column header instead of relying on magic indexes."""

    normalized_headers = validate_headers(headers)
    cells = list(row)
    if len(cells) < len(normalized_headers):
        cells.extend([""] * (len(normalized_headers) - len(cells)))

    raw = {}
    for header, value in zip(normalized_headers, cells):
        spec = HEADER_TO_SPEC[header]
        if not spec.generated:
            raw[spec.key] = "" if value is None else value
    return ProductRecord.from_mapping(raw)


def rows_to_products(
    headers: Sequence[Any], rows: Iterable[Sequence[Any]]
) -> List[ProductRecord]:
    normalized_headers = validate_headers(headers)
    products: List[ProductRecord] = []
    for row in rows:
        cells = list(row)
        if not any(value not in (None, "") for value in cells):
            continue
        products.append(row_to_product(normalized_headers, cells))
    return products

