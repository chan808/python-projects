"""Safe product stores for Excel and Google Sheets.

Excel writes are transactional at the file level: the updated workbook is saved
beside the destination, the old file is backed up, and ``os.replace`` commits the
new file atomically.  Google Sheets cannot provide that filesystem guarantee;
its ``SaveResult.atomic`` flag and warning make the limitation explicit.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Protocol, Sequence, Tuple, Union

from .models import (
    FileLockedError,
    ProductInput,
    ProductRecord,
    QualityError,
    QualityReport,
    SaveResult,
    SchemaMismatchError,
    SheetNameCollisionError,
    WriteMode,
    coerce_product_records,
    evaluate_quality,
)
from .locks import LockUnavailableError, advisory_file_lock
from .schema import SHEET_HEADERS, product_to_row, rows_to_products, validate_headers


_EXCEL_INVALID_SHEET_CHARS = re.compile(r"[:\\/?*\[\]]")
_GOOGLE_INVALID_SHEET_CHARS = re.compile(r"[\\/?*\[\]]")
_SHEET_IDENTITY_COMMENT_PREFIX = "crawler_core.original_sheet_name="
_REMOTE_NON_ATOMIC_WARNING = (
    "Google Sheets API는 파일 교체 트랜잭션을 지원하지 않아 저장이 원자적이지 않습니다."
)


def _extra_column_error(location: str, coordinate: str) -> SchemaMismatchError:
    marker = f"<표준 스키마 밖 데이터: {coordinate}>"
    return SchemaMismatchError(
        SHEET_HEADERS,
        tuple(SHEET_HEADERS) + (marker,),
        location=location,
    )


def _encode_sheet_identity(name: str) -> str:
    return _SHEET_IDENTITY_COMMENT_PREFIX + json.dumps(name, ensure_ascii=False)


def _decode_sheet_identity(value: object) -> Optional[str]:
    if not isinstance(value, str) or not value.startswith(
        _SHEET_IDENTITY_COMMENT_PREFIX
    ):
        return None
    encoded = value[len(_SHEET_IDENTITY_COMMENT_PREFIX) :]
    try:
        decoded = json.loads(encoded)
    except (TypeError, ValueError):
        return None
    return decoded if isinstance(decoded, str) else None


class ProductStore(Protocol):
    @property
    def output_location(self) -> str:
        ...

    def load_category(self, category_name: str) -> List[ProductRecord]:
        ...

    def save_category(
        self,
        category_name: str,
        products: Iterable[ProductInput],
        mode: Union[WriteMode, str] = WriteMode.UPSERT,
        *,
        quality_report: Optional[QualityReport] = None,
        allow_unsafe_overwrite: bool = False,
    ) -> SaveResult:
        ...


def sanitize_excel_sheet_name(name: str) -> str:
    sanitized = _EXCEL_INVALID_SHEET_CHARS.sub("_", str(name)).strip()
    return sanitized[:31] or "Sheet1"


def sanitize_google_sheet_name(name: str) -> str:
    sanitized = _GOOGLE_INVALID_SHEET_CHARS.sub("_", str(name)).strip()
    return sanitized[:100] or "Sheet1"


def _quality_warnings(report: QualityReport) -> Tuple[str, ...]:
    return tuple(issue.message for issue in report.issues)


def _validated_report(
    records: Sequence[ProductRecord],
    existing: Sequence[ProductRecord],
    expected_category: str,
    mode: WriteMode,
    quality_report: Optional[QualityReport],
    allow_unsafe_overwrite: bool,
) -> QualityReport:
    previous_count = len(existing)
    supplied_report = quality_report
    if supplied_report is not None and supplied_report.record_count != len(records):
        raise QualityError(
            "품질 보고서의 상품 수가 실제 저장 입력과 다릅니다: "
            f"report={supplied_report.record_count}, input={len(records)}"
        )
    if (
        supplied_report is not None
        and supplied_report.previous_count is not None
        and supplied_report.previous_count != previous_count
    ):
        raise QualityError(
            "품질 보고서 작성 후 기존 상품 수가 바뀌었습니다. 안전을 위해 다시 수집해 주세요: "
            f"report={supplied_report.previous_count}, current={previous_count}"
        )

    # Never trust a caller-supplied ``previous_count=None`` to decide whether
    # deleting existing rows is safe. Re-evaluate against the rows observed
    # inside the storage lock while carrying over only explicit crawl signals.
    actual_report = evaluate_quality(
        records,
        previous_count=previous_count,
        previous_identities=(record.identity for record in existing),
        expected_category=expected_category,
        incomplete_scroll=(
            supplied_report.incomplete_scroll if supplied_report is not None else False
        ),
        incomplete_detail_count=(
            supplied_report.incomplete_detail_count
            if supplied_report is not None
            else 0
        ),
    )
    if supplied_report is None:
        report = actual_report
    else:
        # The store's own policy may be stricter than the caller's, but must
        # never weaken a caller-supplied blocking issue (for example a custom
        # 80% sudden-drop threshold). Frozen QualityIssue values are hashable,
        # so this also removes exact duplicates without losing order.
        merged_issues = tuple(
            dict.fromkeys(actual_report.issues + supplied_report.issues)
        )
        report = QualityReport(
            record_count=actual_report.record_count,
            previous_count=actual_report.previous_count,
            incomplete_scroll=actual_report.incomplete_scroll,
            issues=merged_issues,
            incomplete_detail_count=actual_report.incomplete_detail_count,
        )
    report.raise_for(
        mode,
        allow_unsafe_overwrite=allow_unsafe_overwrite,
    )
    return report


def _merge_upsert(
    existing: Sequence[ProductRecord], incoming: Sequence[ProductRecord]
) -> Tuple[List[ProductRecord], int, int, int]:
    """Return final rows and inserted/updated/preserved counts.

    Existing rows absent from the incoming crawl stay in place.  For a matching
    identity, non-empty incoming fields update the row while omitted/blank detail
    fields remain intact.  A duplicate identity within the incoming batch is
    last-write-wins without creating a second row.  Anonymous records cannot be
    matched and are appended.
    """

    final = [ProductRecord.from_mapping(record) for record in existing]
    reference_to_index: Dict[str, int] = {}
    url_to_indexes: Dict[str, List[int]] = {}
    for index, record in enumerate(final):
        if record.reference:
            reference_to_index.setdefault(record.reference, index)
        if record.url:
            url_to_indexes.setdefault(record.url, []).append(index)
    updated_existing_indexes = set()
    inserted_indexes = set()
    existing_count = len(final)

    for record in incoming:
        copied = ProductRecord.from_mapping(record)
        index = reference_to_index.get(copied.reference) if copied.reference else None
        if index is None and copied.url:
            candidates = url_to_indexes.get(copied.url, [])
            if len(candidates) == 1:
                candidate = candidates[0]
                candidate_reference = final[candidate].reference
                # URL fallback is safe when either side has no reference. If
                # both references exist and differ, they may be product
                # variants sharing one canonical page and must stay separate.
                if not copied.reference or not candidate_reference:
                    index = candidate

        if index is not None:
            previous = final[index]
            merged = _merge_non_empty_fields(previous, copied)
            final[index] = merged

            if previous.url and previous.url != merged.url:
                old_indexes = url_to_indexes.get(previous.url, [])
                url_to_indexes[previous.url] = [item for item in old_indexes if item != index]
            if merged.url:
                indexes = url_to_indexes.setdefault(merged.url, [])
                if index not in indexes:
                    indexes.append(index)
            if merged.reference:
                reference_to_index.setdefault(merged.reference, index)
            if index < existing_count:
                updated_existing_indexes.add(index)
            else:
                inserted_indexes.add(index)
            continue

        index = len(final)
        final.append(copied)
        inserted_indexes.add(index)
        if copied.reference:
            reference_to_index.setdefault(copied.reference, index)
        if copied.url:
            url_to_indexes.setdefault(copied.url, []).append(index)

    inserted_count = len(inserted_indexes)
    updated_count = len(updated_existing_indexes)
    preserved_count = len(existing) - updated_count
    return final, inserted_count, updated_count, preserved_count


def _merge_non_empty_fields(
    existing: ProductRecord, incoming: ProductRecord
) -> ProductRecord:
    merged_values = existing.to_mapping()
    for key, value in incoming.to_mapping().items():
        if value is None or (isinstance(value, str) and not value.strip()):
            continue
        merged_values[key] = value
    merged = ProductRecord.from_mapping(merged_values)
    merged.metadata.update(existing.metadata)
    merged.metadata.update(incoming.metadata)
    return merged


def _save_message(
    category_name: str, mode: WriteMode, written_count: int, final_count: int
) -> str:
    labels = {
        WriteMode.OVERWRITE: "덮어쓰기",
        WriteMode.UPSERT: "안전 병합",
        WriteMode.APPEND: "이어쓰기",
    }
    return (
        f"{category_name}: {labels[mode]}로 {written_count}건 반영 "
        f"(최종 {final_count}건)"
    )


class ExcelProductStore:
    """Atomic, schema-safe storage for one Excel workbook."""

    def __init__(self, file_path: Union[str, Path], *, backups_to_keep: int = 5) -> None:
        if backups_to_keep < 0:
            raise ValueError("backups_to_keep는 0 이상이어야 합니다.")
        self.file_path = Path(file_path)
        self.backups_to_keep = backups_to_keep

    @property
    def output_location(self) -> str:
        return str(self.file_path)

    @property
    def backup_directory(self) -> Path:
        return self.file_path.parent / ".backups"

    def load_category(self, category_name: str) -> List[ProductRecord]:
        if not self.file_path.exists():
            return []

        from openpyxl import load_workbook

        workbook = load_workbook(self.file_path, data_only=False)
        try:
            sheet_name = sanitize_excel_sheet_name(category_name)
            worksheet = self._find_worksheet(workbook, sheet_name)
            if worksheet is None:
                return []
            if self._is_blank_default_sheet(workbook, worksheet):
                return []
            self._assert_sheet_identity(worksheet, str(category_name), sheet_name)
            return self._read_worksheet(worksheet)
        finally:
            workbook.close()

    def save_category(
        self,
        category_name: str,
        products: Iterable[ProductInput],
        mode: Union[WriteMode, str] = WriteMode.UPSERT,
        *,
        quality_report: Optional[QualityReport] = None,
        allow_unsafe_overwrite: bool = False,
    ) -> SaveResult:
        from openpyxl import Workbook, load_workbook

        resolved_mode = WriteMode.coerce(mode)
        records = coerce_product_records(products)
        requested_name = str(category_name)
        sheet_name = sanitize_excel_sheet_name(requested_name)
        self.file_path.parent.mkdir(parents=True, exist_ok=True)

        with self._exclusive_lock():
            workbook = load_workbook(self.file_path) if self.file_path.exists() else Workbook()
            temp_path: Optional[Path] = None
            try:
                worksheet, created = self._get_or_create_worksheet(
                    workbook, requested_name, sheet_name
                )
                existing = [] if created else self._read_worksheet(worksheet)
                report = _validated_report(
                    records,
                    existing,
                    requested_name,
                    resolved_mode,
                    quality_report,
                    allow_unsafe_overwrite,
                )

                if resolved_mode == WriteMode.OVERWRITE:
                    final = [ProductRecord.from_mapping(record) for record in records]
                    inserted_count = len(final)
                    updated_count = 0
                    preserved_count = 0
                    deleted_count = len(existing)
                    written_count = len(final)
                elif resolved_mode == WriteMode.APPEND:
                    final = [ProductRecord.from_mapping(record) for record in existing]
                    final.extend(ProductRecord.from_mapping(record) for record in records)
                    inserted_count = len(records)
                    updated_count = 0
                    preserved_count = len(existing)
                    deleted_count = 0
                    written_count = len(records)
                else:
                    (
                        final,
                        inserted_count,
                        updated_count,
                        preserved_count,
                    ) = _merge_upsert(existing, records)
                    deleted_count = 0
                    written_count = inserted_count + updated_count

                if resolved_mode == WriteMode.APPEND:
                    if created:
                        self._write_headers(worksheet)
                    self._append_worksheet_rows(
                        worksheet,
                        records,
                        start_number=len(existing) + 1,
                    )
                else:
                    self._write_worksheet(worksheet, final)
                self._write_sheet_identity(worksheet, requested_name)
                temp_path = self._save_to_sibling_temp(workbook)
            finally:
                workbook.close()

            backup_path: Optional[Path] = None
            warnings = list(_quality_warnings(report))
            try:
                if self.file_path.exists() and self.backups_to_keep:
                    backup_path = self._create_backup()
                os.replace(str(temp_path), str(self.file_path))
                temp_path = None
                if self.backups_to_keep:
                    try:
                        self._prune_backups()
                    except OSError as exc:
                        warnings.append(f"오래된 백업 정리에 실패했습니다: {exc}")
            except Exception as exc:
                # The destination was not replaced, so its just-created duplicate
                # backup is unnecessary and should not defeat retention limits.
                if backup_path is not None:
                    try:
                        backup_path.unlink(missing_ok=True)
                    except OSError:
                        pass
                if isinstance(exc, PermissionError):
                    raise FileLockedError(
                        "엑셀 파일이 사용 중입니다. 닫은 후 다시 시도하세요: "
                        f"{self.file_path.name}"
                    ) from exc
                raise
            finally:
                if temp_path is not None:
                    temp_path.unlink(missing_ok=True)

        return SaveResult(
            mode=resolved_mode,
            category_name=requested_name,
            sheet_name=sheet_name,
            input_count=len(records),
            written_count=written_count,
            previous_count=len(existing),
            final_count=len(final),
            inserted_count=inserted_count,
            updated_count=updated_count,
            preserved_count=preserved_count,
            deleted_count=deleted_count,
            output_location=self.output_location,
            message=_save_message(
                requested_name, resolved_mode, written_count, len(final)
            ),
            atomic=True,
            backup_path=backup_path,
            warnings=tuple(warnings),
        )

    @staticmethod
    def _is_blank_default_sheet(workbook, worksheet) -> bool:
        return (
            len(workbook.sheetnames) == 1
            and worksheet.title == "Sheet"
            and worksheet.max_row == 1
            and worksheet.max_column == 1
            and worksheet.cell(1, 1).value is None
        )

    def _get_or_create_worksheet(self, workbook, requested_name: str, sheet_name: str):
        worksheet = self._find_worksheet(workbook, sheet_name)
        if worksheet is not None:
            if self._is_blank_default_sheet(workbook, worksheet):
                worksheet.title = sheet_name
                return worksheet, True
            self._assert_sheet_identity(worksheet, requested_name, sheet_name)
            return worksheet, False

        active = workbook.active
        if self._is_blank_default_sheet(workbook, active):
            active.title = sheet_name
            return active, True
        return workbook.create_sheet(title=sheet_name), True

    @staticmethod
    def _find_worksheet(workbook, sheet_name: str):
        folded = sheet_name.casefold()
        for existing_title in workbook.sheetnames:
            if existing_title.casefold() == folded:
                return workbook[existing_title]
        return None

    @staticmethod
    def _sheet_identity(worksheet) -> Optional[str]:
        comment = worksheet.cell(1, 1).comment
        return _decode_sheet_identity(comment.text if comment is not None else None)

    def _assert_sheet_identity(
        self, worksheet, requested_name: str, sheet_name: str
    ) -> None:
        existing_name = self._sheet_identity(worksheet)
        if existing_name is not None:
            if existing_name != requested_name:
                raise SheetNameCollisionError(
                    requested_name, existing_name, sheet_name
                )
            return

        # A legacy exact-title sheet is unambiguous.  If sanitization/truncation
        # was necessary, claiming an unmarked sheet could silently target another
        # category, so fail closed.
        if requested_name != worksheet.title:
            raise SheetNameCollisionError(
                requested_name, worksheet.title, sheet_name
            )

    @staticmethod
    def _write_sheet_identity(worksheet, requested_name: str) -> None:
        from openpyxl.comments import Comment

        worksheet.cell(1, 1).comment = Comment(
            _encode_sheet_identity(requested_name),
            "crawler_core",
        )

    @staticmethod
    def _header_values(worksheet) -> Tuple[object, ...]:
        return tuple(
            worksheet.cell(1, column).value
            for column in range(1, worksheet.max_column + 1)
        )

    def _read_worksheet(self, worksheet) -> List[ProductRecord]:
        self._assert_no_extra_cells(worksheet)
        headers = self._header_values(worksheet)
        validate_headers(headers, location=worksheet.title)
        rows = worksheet.iter_rows(
            min_row=2,
            max_col=len(SHEET_HEADERS),
            values_only=True,
        )
        return rows_to_products(SHEET_HEADERS, rows)

    @staticmethod
    def _assert_no_extra_cells(worksheet) -> None:
        if worksheet.max_column <= len(SHEET_HEADERS):
            return
        for row in worksheet.iter_rows(
            min_row=1,
            max_row=worksheet.max_row,
            min_col=len(SHEET_HEADERS) + 1,
            max_col=worksheet.max_column,
        ):
            for cell in row:
                if (
                    cell.value not in (None, "")
                    or cell.comment is not None
                    or cell.hyperlink is not None
                ):
                    raise _extra_column_error(worksheet.title, cell.coordinate)

    @staticmethod
    def _write_worksheet(worksheet, products: Sequence[ProductRecord]) -> None:
        if worksheet.max_row:
            worksheet.delete_rows(1, worksheet.max_row)
        ExcelProductStore._write_headers(worksheet)
        ExcelProductStore._append_worksheet_rows(
            worksheet, products, start_number=1
        )

    @staticmethod
    def _write_headers(worksheet) -> None:
        for column, header in enumerate(SHEET_HEADERS, start=1):
            worksheet.cell(1, column, header)

    @staticmethod
    def _append_worksheet_rows(
        worksheet,
        products: Sequence[ProductRecord],
        *,
        start_number: int,
    ) -> None:
        first_excel_row = worksheet.max_row + 1
        for offset, product in enumerate(products):
            row_number = start_number + offset
            values = product_to_row(product, row_number)
            excel_row = first_excel_row + offset
            for column, value in enumerate(values, start=1):
                cell = worksheet.cell(excel_row, column, value)
                # A scraped text value beginning with '=' must remain text, not
                # become an executable Excel formula when the workbook is opened.
                if isinstance(value, str) and value.startswith("="):
                    cell.data_type = "s"

    def _save_to_sibling_temp(self, workbook) -> Path:
        descriptor, raw_path = tempfile.mkstemp(
            prefix=f".{self.file_path.stem}.",
            suffix=".tmp.xlsx",
            dir=str(self.file_path.parent),
        )
        os.close(descriptor)
        temp_path = Path(raw_path)
        try:
            workbook.save(temp_path)
            # Windows requires a writable descriptor for ``fsync``.
            with temp_path.open("r+b") as saved_file:
                os.fsync(saved_file.fileno())
            return temp_path
        except Exception:
            temp_path.unlink(missing_ok=True)
            raise

    def _create_backup(self) -> Path:
        self.backup_directory.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup_path = self.backup_directory / (
            f"{self.file_path.stem}.{timestamp}.backup{self.file_path.suffix}"
        )
        try:
            shutil.copy2(self.file_path, backup_path)
        except Exception:
            backup_path.unlink(missing_ok=True)
            raise
        return backup_path

    def _prune_backups(self) -> None:
        pattern = f"{self.file_path.stem}.*.backup{self.file_path.suffix}"
        backups = sorted(
            self.backup_directory.glob(pattern),
            key=lambda path: (path.stat().st_mtime_ns, path.name),
            reverse=True,
        )
        for stale_backup in backups[self.backups_to_keep :]:
            stale_backup.unlink()

    @contextmanager
    def _exclusive_lock(self) -> Iterator[None]:
        office_locks = (
            self.file_path.with_name(f"~${self.file_path.name}"),
            self.file_path.with_name(f".~${self.file_path.name}"),
            self.file_path.with_name(f".~lock.{self.file_path.name}#"),
        )
        for office_lock in office_locks:
            if office_lock.exists():
                raise FileLockedError(
                    f"엑셀 파일이 열려 있습니다. 닫은 후 다시 시도하세요: {self.file_path.name}"
                )

        lock_path = self.file_path.with_name(f".{self.file_path.name}.crawler.lock")
        try:
            with advisory_file_lock(lock_path):
                yield
        except LockUnavailableError as exc:
            raise FileLockedError(
                f"다른 수집 작업이 같은 파일을 저장 중입니다: {self.file_path.name}"
            ) from exc


class GoogleSheetsProductStore:
    """Product store with the same merge/schema contract for Google Sheets.

    The supplied object is a gspread ``Spreadsheet`` (or a compatible fake in
    tests).  Remote writes are explicitly non-atomic and do not create backups.
    """

    def __init__(self, spreadsheet, *, initial_rows: int = 5000) -> None:
        self.spreadsheet = spreadsheet
        self.initial_rows = initial_rows
        self._sheet_aliases: Dict[str, str] = {}

    @property
    def output_location(self) -> str:
        return str(
            getattr(self.spreadsheet, "url", None)
            or getattr(self.spreadsheet, "title", "Google Sheets")
        )

    def load_category(self, category_name: str) -> List[ProductRecord]:
        requested_name = str(category_name)
        sheet_name = sanitize_google_sheet_name(requested_name)
        worksheet = self._find_worksheet(sheet_name)
        if worksheet is None:
            return []
        self._claim_or_validate_alias(
            requested_name, sheet_name, existing=True, worksheet=worksheet
        )
        return self._read_worksheet(worksheet)

    def save_category(
        self,
        category_name: str,
        products: Iterable[ProductInput],
        mode: Union[WriteMode, str] = WriteMode.UPSERT,
        *,
        quality_report: Optional[QualityReport] = None,
        allow_unsafe_overwrite: bool = False,
    ) -> SaveResult:
        resolved_mode = WriteMode.coerce(mode)
        records = coerce_product_records(products)
        requested_name = str(category_name)
        sheet_name = sanitize_google_sheet_name(requested_name)
        worksheet = self._find_worksheet(sheet_name)
        created = worksheet is None
        empty_existing = False
        previous_data_extent = 0
        if created:
            self._validate_alias(requested_name, sheet_name, existing=False)
            existing = []
        else:
            self._claim_or_validate_alias(
                requested_name, sheet_name, existing=True, worksheet=worksheet
            )
            header_values = worksheet.row_values(1)
            if not any(value not in (None, "") for value in header_values):
                # A failed first write may have left an empty new tab.  It has no
                # user data to protect and is safe to initialize on retry.
                all_values = worksheet.get_all_values()
                if any(
                    value not in (None, "")
                    for row in all_values
                    for value in row
                ):
                    # Blank header plus lower-row data is an unknown schema, not
                    # a disposable empty tab.
                    validate_headers(header_values, location=worksheet.title)
                existing = []
                empty_existing = True
            else:
                existing, previous_data_extent = self._read_worksheet_state(worksheet)
        report = _validated_report(
            records,
            existing,
            requested_name,
            resolved_mode,
            quality_report,
            allow_unsafe_overwrite,
        )
        if created:
            worksheet = self.spreadsheet.add_worksheet(
                title=sheet_name,
                rows=self.initial_rows,
                cols=len(SHEET_HEADERS),
            )
            self._sheet_aliases[sheet_name] = requested_name

        if resolved_mode == WriteMode.OVERWRITE:
            final = [ProductRecord.from_mapping(record) for record in records]
            inserted_count = len(final)
            updated_count = 0
            preserved_count = 0
            deleted_count = len(existing)
            written_count = len(final)
            self._replace_remote_rows_safely(
                worksheet,
                final,
                previous_data_extent=previous_data_extent,
                created=created,
            )
        elif resolved_mode == WriteMode.APPEND:
            final = [ProductRecord.from_mapping(record) for record in existing]
            final.extend(ProductRecord.from_mapping(record) for record in records)
            inserted_count = len(records)
            updated_count = 0
            preserved_count = len(existing)
            deleted_count = 0
            written_count = len(records)
            if created or empty_existing:
                self._replace_remote_rows_safely(
                    worksheet,
                    final,
                    previous_data_extent=0,
                    created=created,
                )
            elif records:
                rows = [
                    product_to_row(product, index)
                    for index, product in enumerate(
                        records, start=len(existing) + 1
                    )
                ]
                worksheet.append_rows(rows, value_input_option="RAW")
        else:
            (
                final,
                inserted_count,
                updated_count,
                preserved_count,
            ) = _merge_upsert(existing, records)
            deleted_count = 0
            written_count = inserted_count + updated_count
            self._replace_remote_rows_safely(
                worksheet,
                final,
                previous_data_extent=previous_data_extent,
                created=created,
            )

        warnings = list(_quality_warnings(report))
        update_note = getattr(worksheet, "update_note", None)
        if callable(update_note):
            try:
                update_note("A1", _encode_sheet_identity(requested_name))
            except Exception as exc:
                # Product rows are already committed.  Reporting this as a save
                # failure would invite a retry and duplicate APPEND rows.
                warnings.append(
                    f"시트명 충돌 방지 메타데이터를 기록하지 못했습니다: {exc}"
                )
        warnings.append(_REMOTE_NON_ATOMIC_WARNING)
        return SaveResult(
            mode=resolved_mode,
            category_name=requested_name,
            sheet_name=sheet_name,
            input_count=len(records),
            written_count=written_count,
            previous_count=len(existing),
            final_count=len(final),
            inserted_count=inserted_count,
            updated_count=updated_count,
            preserved_count=preserved_count,
            deleted_count=deleted_count,
            output_location=self.output_location,
            message=_save_message(
                requested_name, resolved_mode, written_count, len(final)
            ),
            atomic=False,
            backup_path=None,
            warnings=tuple(warnings),
        )

    def _find_worksheet(self, sheet_name: str):
        try:
            return self.spreadsheet.worksheet(sheet_name)
        except Exception as exc:
            # Import lazily so the Excel-only application path remains isolated
            # from Google credentials and network concerns.
            try:
                import gspread

                not_found = isinstance(exc, gspread.WorksheetNotFound)
            except ImportError:
                not_found = exc.__class__.__name__ == "WorksheetNotFound"
            if not_found or exc.__class__.__name__ == "WorksheetNotFound":
                return None
            raise

    def _claim_or_validate_alias(
        self, requested_name: str, sheet_name: str, *, existing: bool, worksheet=None
    ) -> None:
        self._validate_alias(
            requested_name,
            sheet_name,
            existing=existing,
            worksheet=worksheet,
        )
        self._sheet_aliases[sheet_name] = requested_name

    def _validate_alias(
        self, requested_name: str, sheet_name: str, *, existing: bool, worksheet=None
    ) -> None:
        claimed_name = self._sheet_aliases.get(sheet_name)
        if claimed_name is not None and claimed_name != requested_name:
            raise SheetNameCollisionError(
                requested_name, claimed_name, sheet_name
            )
        if claimed_name is None and existing:
            original_name = None
            if worksheet is not None:
                get_note = getattr(worksheet, "get_note", None)
                if callable(get_note):
                    original_name = _decode_sheet_identity(get_note("A1"))
            if original_name is not None and original_name != requested_name:
                raise SheetNameCollisionError(
                    requested_name, original_name, sheet_name
                )
            if original_name is None and requested_name != sheet_name:
                # An unmarked sanitized title is ambiguous, so fail closed.
                raise SheetNameCollisionError(
                    requested_name, sheet_name, sheet_name
                )

    @staticmethod
    def _read_worksheet(worksheet) -> List[ProductRecord]:
        products, _extent = GoogleSheetsProductStore._read_worksheet_state(worksheet)
        return products

    @staticmethod
    def _read_worksheet_state(worksheet) -> Tuple[List[ProductRecord], int]:
        headers = worksheet.row_values(1)
        validate_headers(headers, location=worksheet.title)
        all_values = worksheet.get_all_values()
        for row_number, row in enumerate(all_values, start=1):
            for column_number, value in enumerate(
                row[len(SHEET_HEADERS) :], start=len(SHEET_HEADERS) + 1
            ):
                if value not in (None, ""):
                    coordinate = f"R{row_number}C{column_number}"
                    raise _extra_column_error(worksheet.title, coordinate)
        return (
            rows_to_products(SHEET_HEADERS, all_values[1:]),
            max(0, len(all_values) - 1),
        )

    def _replace_remote_rows_safely(
        self,
        worksheet,
        products: Sequence[ProductRecord],
        *,
        previous_data_extent: int,
        created: bool,
    ) -> None:
        try:
            self._replace_remote_rows(
                worksheet,
                products,
                previous_data_extent=previous_data_extent,
            )
        except Exception:
            if created:
                deleted = False
                delete_worksheet = getattr(self.spreadsheet, "del_worksheet", None)
                if callable(delete_worksheet):
                    try:
                        delete_worksheet(worksheet)
                        deleted = True
                    except Exception:
                        pass
                if deleted:
                    self._sheet_aliases.pop(worksheet.title, None)
                else:
                    # If cleanup itself is unavailable, leave enough identity
                    # metadata for a later store instance to reuse the empty tab.
                    original_name = self._sheet_aliases.get(worksheet.title)
                    update_note = getattr(worksheet, "update_note", None)
                    if original_name is not None and callable(update_note):
                        try:
                            update_note(
                                "A1", _encode_sheet_identity(original_name)
                            )
                        except Exception:
                            pass
            raise

    @staticmethod
    def _replace_remote_rows(
        worksheet,
        products: Sequence[ProductRecord],
        *,
        previous_data_extent: int,
    ) -> None:
        rows = [list(SHEET_HEADERS)]
        rows.extend(
            product_to_row(product, row_number)
            for row_number, product in enumerate(products, start=1)
        )
        # Write the replacement and blank any old tail in one values.update call.
        # A network failure therefore happens before an eager clear can destroy
        # the previous sheet, while formatting and dimensions remain untouched.
        final_data_rows = max(len(products), previous_data_extent)
        rows.extend(
            [""] * len(SHEET_HEADERS)
            for _ in range(final_data_rows - len(products))
        )
        end_row = final_data_rows + 1
        worksheet.update(
            values=rows,
            range_name=f"A1:J{end_row}",
            raw=True,
        )
