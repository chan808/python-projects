"""Typed records and result models used by the crawler core.

The legacy scrapers intentionally keep returning dictionaries.  ``ProductRecord``
therefore accepts mappings at the boundary while giving the rest of the
application a small, explicit, typed contract.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union
from urllib.parse import urlsplit


PRODUCT_FIELDS: Tuple[str, ...] = (
    "name",
    "reference",
    "colors",
    "material",
    "category",
    "price",
    "sizes",
    "description",
    "url",
)


def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


@dataclass
class ProductRecord(Mapping[str, Any]):
    """A product record that remains compatible with the legacy raw mappings.

    Unknown public keys are kept in ``extras`` so a scraper can add data without
    losing it while records move through the core.  Keys beginning with ``_`` are
    treated as internal metadata and are excluded from ``to_mapping()`` and all
    schema exports by default.
    """

    name: str = ""
    reference: str = ""
    colors: str = ""
    material: str = ""
    category: str = ""
    price: Any = ""
    sizes: str = ""
    description: str = ""
    url: str = ""
    extras: Dict[str, Any] = field(default_factory=dict, repr=False)
    metadata: Dict[str, Any] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        self.name = _text(self.name)
        self.reference = _text(self.reference)
        self.colors = _text(self.colors)
        self.material = _text(self.material)
        self.category = _text(self.category)
        self.sizes = _text(self.sizes)
        self.description = _text(self.description)
        self.url = _text(self.url)
        self.extras = dict(self.extras)
        self.metadata = dict(self.metadata)

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any]) -> "ProductRecord":
        """Create a record from a legacy scraper mapping.

        ``ProductRecord`` instances are copied as well, preventing callers from
        accidentally mutating a record held by a store.
        """

        if isinstance(raw, cls):
            return cls(
                name=raw.name,
                reference=raw.reference,
                colors=raw.colors,
                material=raw.material,
                category=raw.category,
                price=raw.price,
                sizes=raw.sizes,
                description=raw.description,
                url=raw.url,
                extras=raw.extras,
                metadata=raw.metadata,
            )

        values = dict(raw)
        supplied_metadata = values.pop("metadata", {})
        metadata: Dict[str, Any] = (
            dict(supplied_metadata) if isinstance(supplied_metadata, Mapping) else {}
        )
        for key in list(values):
            if isinstance(key, str) and key.startswith("_"):
                metadata[key] = values.pop(key)

        known = {key: values.pop(key, "") for key in PRODUCT_FIELDS}
        return cls(**known, extras=values, metadata=metadata)

    @classmethod
    def from_raw(cls, raw: Mapping[str, Any]) -> "ProductRecord":
        """Backward-friendly alias for :meth:`from_mapping`."""

        return cls.from_mapping(raw)

    @property
    def identity(self) -> str:
        """Stable row identity: reference/SKU first, URL as the fallback."""

        return self.reference or self.url

    def to_mapping(self, *, include_metadata: bool = False) -> Dict[str, Any]:
        """Return a fresh legacy-compatible mapping.

        Internal metadata is opt-in so it cannot leak into Excel or Google Sheets
        through ordinary export paths.
        """

        result: Dict[str, Any] = {
            "name": self.name,
            "reference": self.reference,
            "colors": self.colors,
            "material": self.material,
            "category": self.category,
            "price": self.price,
            "sizes": self.sizes,
            "description": self.description,
            "url": self.url,
        }
        result.update(self.extras)
        if include_metadata:
            result.update(self.metadata)
        return result

    def to_raw(self, *, include_metadata: bool = False) -> Dict[str, Any]:
        """Backward-friendly alias for :meth:`to_mapping`."""

        return self.to_mapping(include_metadata=include_metadata)

    def __getitem__(self, key: str) -> Any:
        if key in PRODUCT_FIELDS:
            return getattr(self, key)
        if key in self.extras:
            return self.extras[key]
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        yield from PRODUCT_FIELDS
        yield from self.extras

    def __len__(self) -> int:
        return len(PRODUCT_FIELDS) + len(self.extras)


ProductInput = Union[ProductRecord, Mapping[str, Any]]


def coerce_product_records(products: Iterable[ProductInput]) -> List[ProductRecord]:
    """Materialize product inputs exactly once as independent typed records."""

    records: List[ProductRecord] = []
    for product in products:
        if not isinstance(product, Mapping):
            raise TypeError("상품 데이터는 mapping 또는 ProductRecord여야 합니다.")
        records.append(ProductRecord.from_mapping(product))
    return records


class WriteMode(str, Enum):
    OVERWRITE = "overwrite"
    UPSERT = "upsert"
    APPEND = "append"

    @classmethod
    def coerce(cls, value: Union["WriteMode", str]) -> "WriteMode":
        if isinstance(value, cls):
            return value
        try:
            return cls(str(value).strip().lower())
        except ValueError as exc:
            supported = ", ".join(mode.value for mode in cls)
            raise ValueError(
                f"지원하지 않는 저장 모드입니다: {value!r} ({supported})"
            ) from exc


class QualityIssueCode(str, Enum):
    EMPTY_RESULT = "empty_result"
    MISSING_NAME = "missing_name"
    MISSING_CATEGORY = "missing_category"
    CATEGORY_MISMATCH = "category_mismatch"
    MISSING_IDENTITY = "missing_identity"
    MISSING_PRICE = "missing_price"
    EXCESSIVE_MISSING_PRICE = "excessive_missing_price"
    INVALID_URL = "invalid_url"
    DUPLICATE_IDENTITY = "duplicate_identity"
    LOW_IDENTITY_OVERLAP = "low_identity_overlap"
    SUDDEN_DROP = "sudden_drop"
    INCOMPLETE_SCROLL = "incomplete_scroll"
    INCOMPLETE_DETAILS = "incomplete_details"


@dataclass(frozen=True)
class QualityIssue:
    code: QualityIssueCode
    message: str
    count: int = 1
    blocks_overwrite: bool = False


@dataclass(frozen=True)
class QualityReport:
    record_count: int
    previous_count: Optional[int]
    incomplete_scroll: bool
    issues: Tuple[QualityIssue, ...] = ()
    incomplete_detail_count: int = 0

    @property
    def blocking_issues(self) -> Tuple[QualityIssue, ...]:
        return tuple(issue for issue in self.issues if issue.blocks_overwrite)

    @property
    def warnings(self) -> Tuple[QualityIssue, ...]:
        return tuple(issue for issue in self.issues if not issue.blocks_overwrite)

    @property
    def can_overwrite(self) -> bool:
        return not self.blocking_issues

    @property
    def is_clean(self) -> bool:
        return not self.issues

    def has_issue(self, code: QualityIssueCode) -> bool:
        return any(issue.code == code for issue in self.issues)

    def issue_count(self, code: QualityIssueCode) -> int:
        return sum(issue.count for issue in self.issues if issue.code == code)

    def raise_for(
        self,
        mode: Union[WriteMode, str],
        *,
        allow_unsafe_overwrite: bool = False,
    ) -> None:
        resolved_mode = WriteMode.coerce(mode)
        structural_codes = {
            QualityIssueCode.EMPTY_RESULT,
            QualityIssueCode.MISSING_NAME,
            QualityIssueCode.MISSING_CATEGORY,
            QualityIssueCode.CATEGORY_MISMATCH,
            QualityIssueCode.MISSING_IDENTITY,
            QualityIssueCode.DUPLICATE_IDENTITY,
            QualityIssueCode.INVALID_URL,
        }
        if any(issue.code in structural_codes for issue in self.blocking_issues):
            raise QualityGateError(self)
        if resolved_mode != WriteMode.OVERWRITE or self.can_overwrite:
            return
        overridable_codes = {
            QualityIssueCode.SUDDEN_DROP,
            QualityIssueCode.INCOMPLETE_SCROLL,
            QualityIssueCode.LOW_IDENTITY_OVERLAP,
        }
        has_non_overridable_issue = any(
            issue.code not in overridable_codes for issue in self.blocking_issues
        )
        if has_non_overridable_issue or not allow_unsafe_overwrite:
            raise QualityGateError(self)


@dataclass(frozen=True)
class SaveResult:
    mode: WriteMode
    category_name: str
    sheet_name: str
    input_count: int
    written_count: int
    previous_count: int
    final_count: int
    inserted_count: int = 0
    updated_count: int = 0
    preserved_count: int = 0
    deleted_count: int = 0
    output_location: str = ""
    message: str = ""
    atomic: bool = True
    backup_path: Optional[Path] = None
    warnings: Tuple[str, ...] = ()


class CrawlerCoreError(Exception):
    """Base exception for the v2 crawler core."""


class SchemaError(CrawlerCoreError):
    """Base exception for workbook/sheet schema errors."""


class SchemaMismatchError(SchemaError):
    def __init__(
        self,
        expected: Iterable[Any],
        actual: Iterable[Any],
        *,
        location: str = "",
    ) -> None:
        self.expected = tuple(expected)
        self.actual = tuple(actual)
        self.location = location
        where = f" ({location})" if location else ""
        super().__init__(
            "시트 헤더가 예상 스키마와 다릅니다"
            f"{where}. 기존 데이터는 변경하지 않았습니다. "
            f"예상={list(self.expected)!r}, 실제={list(self.actual)!r}"
        )


class SheetNameCollisionError(SchemaError):
    def __init__(self, requested_name: str, existing_name: str, sanitized_name: str) -> None:
        self.requested_name = requested_name
        self.existing_name = existing_name
        self.sanitized_name = sanitized_name
        super().__init__(
            "시트명 정리 결과가 충돌합니다: "
            f"{requested_name!r}와 {existing_name!r} -> {sanitized_name!r}"
        )


class QualityError(CrawlerCoreError):
    """Base exception for product quality failures."""


class QualityGateError(QualityError):
    def __init__(self, report: QualityReport) -> None:
        self.report = report
        details = "; ".join(issue.message for issue in report.blocking_issues)
        super().__init__(f"안전하지 않은 덮어쓰기를 차단했습니다: {details}")


class StorageError(CrawlerCoreError):
    """Base exception for storage failures."""


class FileLockedError(StorageError, PermissionError):
    """Raised when Excel or another crawler process is using the output file."""


def evaluate_quality(
    products: Iterable[ProductInput],
    *,
    previous_count: Optional[int] = None,
    incomplete_scroll: bool = False,
    incomplete_detail_count: int = 0,
    sudden_drop_ratio: float = 0.5,
    expected_category: Optional[str] = None,
    previous_identities: Optional[Iterable[str]] = None,
) -> QualityReport:
    """Assess whether a crawl result is safe to use for an overwrite.

    Name, category and identity failures are structural and block overwrite.
    Missing prices are reported but remain a warning because legitimate products
    can occasionally be price-on-request.  A result below ``sudden_drop_ratio``
    of the previous count is treated as suspicious.
    """

    if previous_count is not None and previous_count < 0:
        raise ValueError("previous_count는 0 이상이어야 합니다.")
    if not 0 <= sudden_drop_ratio <= 1:
        raise ValueError("sudden_drop_ratio는 0과 1 사이여야 합니다.")
    if expected_category is not None and not str(expected_category).strip():
        raise ValueError("expected_category는 비어 있지 않은 문자열이어야 합니다.")
    if (
        not isinstance(incomplete_detail_count, int)
        or isinstance(incomplete_detail_count, bool)
        or incomplete_detail_count < 0
    ):
        raise ValueError("incomplete_detail_count는 0 이상의 정수여야 합니다.")

    records = coerce_product_records(products)
    current_count = len(records)
    missing_name = sum(not record.name for record in records)
    missing_category = sum(not record.category for record in records)
    category_mismatch = (
        sum(record.category != str(expected_category).strip() for record in records)
        if expected_category is not None
        else 0
    )
    missing_identity = sum(not record.identity for record in records)
    missing_price = sum(
        record.price is None
        or (isinstance(record.price, str) and not record.price.strip())
        for record in records
    )
    invalid_url = sum(
        bool(record.url) and not _is_absolute_http_url(record.url)
        for record in records
    )

    seen = set()
    duplicate_count = 0
    for record in records:
        identity = record.identity
        if not identity:
            continue
        if identity in seen:
            duplicate_count += 1
        else:
            seen.add(identity)

    issues: List[QualityIssue] = []
    if current_count == 0:
        issues.append(
            QualityIssue(
                QualityIssueCode.EMPTY_RESULT,
                "수집된 상품이 없습니다.",
                blocks_overwrite=True,
            )
        )
    if missing_name:
        issues.append(
            QualityIssue(
                QualityIssueCode.MISSING_NAME,
                f"상품명 누락 {missing_name}건",
                missing_name,
                blocks_overwrite=True,
            )
        )
    if missing_category:
        issues.append(
            QualityIssue(
                QualityIssueCode.MISSING_CATEGORY,
                f"카테고리 누락 {missing_category}건",
                missing_category,
                blocks_overwrite=True,
            )
        )
    if category_mismatch:
        issues.append(
            QualityIssue(
                QualityIssueCode.CATEGORY_MISMATCH,
                f"저장 대상 카테고리와 다른 상품 {category_mismatch}건",
                category_mismatch,
                blocks_overwrite=True,
            )
        )
    if missing_identity:
        issues.append(
            QualityIssue(
                QualityIssueCode.MISSING_IDENTITY,
                f"레퍼런스와 링크가 모두 없는 상품 {missing_identity}건",
                missing_identity,
                blocks_overwrite=True,
            )
        )
    if missing_price:
        issues.append(
            QualityIssue(
                QualityIssueCode.MISSING_PRICE,
                f"가격 누락 {missing_price}건",
                missing_price,
                blocks_overwrite=False,
            )
        )
    if current_count >= 3 and missing_price / current_count >= 0.8:
        issues.append(
            QualityIssue(
                QualityIssueCode.EXCESSIVE_MISSING_PRICE,
                "가격 누락 비율이 비정상적으로 높습니다: "
                f"{missing_price}/{current_count}건",
                missing_price,
                blocks_overwrite=True,
            )
        )
    if invalid_url:
        issues.append(
            QualityIssue(
                QualityIssueCode.INVALID_URL,
                f"http/https 절대 링크가 아닌 상품 {invalid_url}건",
                invalid_url,
                blocks_overwrite=True,
            )
        )
    if duplicate_count:
        issues.append(
            QualityIssue(
                QualityIssueCode.DUPLICATE_IDENTITY,
                f"중복 상품 identity {duplicate_count}건",
                duplicate_count,
                blocks_overwrite=True,
            )
        )

    if previous_identities is not None:
        previous_identity_set = {
            str(identity).strip() for identity in previous_identities if str(identity).strip()
        }
        current_identity_set = {record.identity for record in records if record.identity}
        comparison_size = min(len(previous_identity_set), len(current_identity_set))
        if comparison_size >= 3:
            overlap_count = len(previous_identity_set & current_identity_set)
            if overlap_count / comparison_size < 0.1:
                issues.append(
                    QualityIssue(
                        QualityIssueCode.LOW_IDENTITY_OVERLAP,
                        "기존 상품과 새 수집 결과의 상품 구성이 거의 겹치지 않습니다: "
                        f"공통 {overlap_count}/{comparison_size}건",
                        comparison_size - overlap_count,
                        blocks_overwrite=True,
                    )
                )

    if (
        previous_count is not None
        and previous_count > 0
        and current_count < previous_count * sudden_drop_ratio
    ):
        percentage = (current_count / previous_count) * 100
        issues.append(
            QualityIssue(
                QualityIssueCode.SUDDEN_DROP,
                "기존 대비 상품 수가 급감했습니다: "
                f"{previous_count}건 -> {current_count}건 ({percentage:.1f}%)",
                previous_count - current_count,
                blocks_overwrite=True,
            )
        )
    if incomplete_scroll:
        issues.append(
            QualityIssue(
                QualityIssueCode.INCOMPLETE_SCROLL,
                "스크롤 수집이 완료되지 않아 결과가 일부일 수 있습니다.",
                1,
                blocks_overwrite=True,
            )
        )
    if incomplete_detail_count:
        issues.append(
            QualityIssue(
                QualityIssueCode.INCOMPLETE_DETAILS,
                f"상세 수집 미완료 {incomplete_detail_count}건",
                incomplete_detail_count,
                blocks_overwrite=True,
            )
        )

    return QualityReport(
        record_count=current_count,
        previous_count=previous_count,
        incomplete_scroll=incomplete_scroll,
        incomplete_detail_count=incomplete_detail_count,
        issues=tuple(issues),
    )


def _is_absolute_http_url(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
        parsed.port
    except ValueError:
        return False
    return bool(
        parsed.scheme.lower() in {"http", "https"}
        and parsed.netloc
        and hostname
        and not any(character.isspace() for character in value)
    )
