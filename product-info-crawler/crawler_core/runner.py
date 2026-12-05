from __future__ import annotations

import copy
import random
import time
from contextlib import AbstractContextManager, ExitStack
from dataclasses import replace
from pathlib import Path
from typing import Callable, Optional

from crawler_core.browser import managed_driver
from crawler_core.checkpoints import CheckpointStore, product_identity
from crawler_core.logging_utils import get_logger
from crawler_core.models import ProductRecord, QualityIssueCode, WriteMode
from crawler_core.run_types import (
    CategoryRunResult,
    CrawlEvent,
    CrawlRequest,
    CrawlRunSummary,
    EventHandler,
    EventKind,
    SiteAccessDenied,
)
from crawler_core.storage import evaluate_quality
from scrapers.registry import get_scraper_class


DriverContextFactory = Callable[[dict, bool], AbstractContextManager]
ScraperResolver = Callable[[str], type]
logger = get_logger()


def _no_events(_: CrawlEvent) -> None:
    return None


def _issue_text(issue) -> str:
    return str(getattr(issue, "message", issue))


def _record_mapping(record) -> dict:
    if isinstance(record, ProductRecord):
        return record.to_mapping()
    if hasattr(record, "to_mapping"):
        return record.to_mapping()
    return dict(record)


def _reuse_existing_details(products: list[dict], existing_records: list) -> int:
    existing_by_identity = {}
    for record in existing_records:
        mapping = _record_mapping(record)
        identity = product_identity(mapping)
        if identity:
            existing_by_identity[identity] = mapping

    reused = 0
    for product in products:
        detail_status = str(product.get("_detail_status") or "").strip().casefold()
        # Checkpoint state is newer and more authoritative than an exported row.
        # Completed values must not be replaced by an older workbook, while
        # failed/pending attempts must remain eligible for a fresh retry.
        if detail_status in {"complete", "failed", "pending"} or product.get(
            "_detail_done"
        ):
            continue
        previous = existing_by_identity.get(product_identity(product))
        if not previous:
            continue
        # A listing-only color is not enough evidence that detail collection was
        # completed. Reuse only rows with at least one detail-specific field.
        if not any(previous.get(field) for field in ("description", "material", "sizes")):
            continue
        for field in ("colors", "material", "sizes", "description"):
            value = previous.get(field)
            if value not in (None, ""):
                product[field] = value
        product["_detail_done"] = True
        product["_detail_status"] = "complete"
        reused += 1
    return reused


class CrawlRunner:
    """UI-independent orchestration for one brand crawl.

    Scrapers remain compatibility adapters returning dictionaries. The runner
    owns browser lifetime, resumable detail checkpoints, quality gates and the
    final storage transaction, so partial work is never presented as a complete
    export.
    """

    def __init__(
        self,
        checkpoint_store: CheckpointStore,
        *,
        driver_context_factory: DriverContextFactory = managed_driver,
        scraper_resolver: ScraperResolver = get_scraper_class,
        sleep_fn: Callable[[float], None] = time.sleep,
    ):
        self.checkpoint_store = checkpoint_store
        self.driver_context_factory = driver_context_factory
        self.scraper_resolver = scraper_resolver
        self.sleep_fn = sleep_fn

    def run(
        self,
        request: CrawlRequest,
        product_store,
        on_event: Optional[EventHandler] = None,
    ) -> CrawlRunSummary:
        event_handler = on_event or _no_events
        summary = CrawlRunSummary(
            request.brand_id,
            request.brand_name,
            str(product_store.output_location),
        )
        def emit(event: CrawlEvent) -> None:
            try:
                event_handler(event)
            except Exception as exc:
                logger.exception("crawl event handler failed: kind=%s", event.kind)
                if len(summary.event_errors) < 5:
                    summary.event_errors.append(f"{event.kind.value}: {exc}")

        try:
            request = self._validated_request(request)
        except Exception as exc:
            summary.fatal_error = str(exc)
            emit(CrawlEvent(EventKind.RUN_FAILED, f"실행 요청을 확인하지 못했습니다: {exc}"))
        else:
            emit(CrawlEvent(EventKind.RUN_STARTED, f"{request.brand_name} 수집을 시작합니다."))

        if not summary.fatal_error:
            try:
                config = request.config
                with ExitStack() as run_locks:
                    # Stable ordering avoids lock-order inversions when two runs
                    # select overlapping category sets.
                    for category_name in sorted(request.selected_categories):
                        run_locks.enter_context(
                            self.checkpoint_store.category_lock(
                                request.brand_id, category_name
                            )
                        )
                    scraper_cls = self.scraper_resolver(request.scraper_key)
                    requires_driver = bool(getattr(scraper_cls, "requires_driver", True))
                    with self.driver_context_factory(config, requires_driver) as driver:
                        scraper = scraper_cls(driver, config)
                        self._run_categories(request, product_store, scraper, summary, emit)
            except Exception as exc:
                logger.exception("crawl startup failed for brand=%s", request.brand_id)
                summary.fatal_error = str(exc)
                emit(CrawlEvent(EventKind.RUN_FAILED, f"실행을 시작하지 못했습니다: {exc}"))

        summary.finish()
        emit(
            CrawlEvent(
                EventKind.RUN_COMPLETE,
                (
                    f"실행 실패: {summary.fatal_error}"
                    if summary.fatal_error
                    else f"완료: 성공 {summary.success_count}, 부분 완료 {summary.partial_count}, "
                    f"보호 차단 {summary.blocked_count}, 실패 {summary.failure_count}"
                ),
            )
        )
        return summary

    @staticmethod
    def _validated_request(request: CrawlRequest) -> CrawlRequest:
        mode = WriteMode.coerce(request.write_mode)
        if not isinstance(request.config, dict):
            raise ValueError("브랜드 설정은 객체여야 합니다.")
        configured_categories = request.config.get("categories")
        if not isinstance(configured_categories, dict) or not configured_categories:
            raise ValueError("브랜드 설정에 카테고리가 없습니다.")
        if not isinstance(request.selected_categories, list) or not request.selected_categories:
            raise ValueError("수집할 카테고리를 하나 이상 선택하세요.")
        if any(
            not isinstance(name, str) or not name.strip()
            for name in request.selected_categories
        ):
            raise ValueError("선택 카테고리 이름은 비어 있지 않은 문자열이어야 합니다.")
        if len(set(request.selected_categories)) != len(request.selected_categories):
            raise ValueError("선택 카테고리에 중복이 있습니다.")
        unknown = [
            name for name in request.selected_categories if name not in configured_categories
        ]
        if unknown:
            raise ValueError(f"설정에 없는 카테고리입니다: {', '.join(unknown)}")

        config = copy.deepcopy(request.config)
        config["project_root"] = str(
            Path(config.get("project_root") or ".").resolve()
        )
        return replace(request, config=config, write_mode=mode.value)

    def _run_categories(self, request, product_store, scraper, summary, emit) -> None:
        configured_categories = request.config.get("categories") or {}
        categories = [
            (name, url)
            for name, url in configured_categories.items()
            if name in request.selected_categories
        ]
        inter_delay = float(
            (request.config.get("scraping_settings") or {}).get("inter_category_delay_sec", 0)
        )

        for index, (category_name, url) in enumerate(categories, start=1):
            result = self._run_category(
                request,
                product_store,
                scraper,
                category_name,
                url,
                index,
                len(categories),
                emit,
            )
            summary.categories.append(result)
            if result.access_denied and request.brand_id == "lv":
                for remaining_name, _ in categories[index:]:
                    summary.categories.append(CategoryRunResult(
                        remaining_name, "not_run", message="사이트 접근 제한으로 미실행"
                    ))
                break

            if inter_delay > 0 and index < len(categories):
                delay = inter_delay * random.uniform(0.8, 1.2)
                emit(
                    CrawlEvent(
                        EventKind.INFO,
                        f"다음 카테고리 전 {delay:.1f}초 대기합니다.",
                        category=category_name,
                    )
                )
                self.sleep_fn(delay)

    def _run_category(
        self,
        request,
        product_store,
        scraper,
        category_name,
        url,
        category_index,
        category_total,
        emit,
    ) -> CategoryRunResult:
        result = CategoryRunResult(category_name, "error")
        emit(
            CrawlEvent(
                EventKind.CATEGORY_STARTED,
                f"{category_index}/{category_total} {category_name} 목록을 수집합니다.",
                category=category_name,
                current=category_index,
                total=category_total,
            )
        )

        try:
            existing_records = product_store.load_category(category_name)
            scraper.last_scroll_note = ""
            products = scraper.parse_category(category_name, url)
            result.parsed_count = len(products)
            emit(
                CrawlEvent(
                    EventKind.LISTING_COMPLETE,
                    f"목록 {len(products)}개를 찾았습니다.",
                    category=category_name,
                    current=len(products),
                    total=len(products),
                )
            )

            scraping_settings = request.config.get("scraping_settings") or {}
            if scraping_settings.get("fetch_detail", False) and products:
                if request.resume_details:
                    result.restored_from_checkpoint = self.checkpoint_store.restore_completed(
                        request.brand_id,
                        category_name,
                        url,
                        products,
                    )
                if request.reuse_exported_details:
                    result.reused_from_export = _reuse_existing_details(products, existing_records)

                def on_progress(current: int, total: int, name: str) -> None:
                    emit(
                        CrawlEvent(
                            EventKind.DETAIL_PROGRESS,
                            f"상세정보 {current}/{total}",
                            category=category_name,
                            current=current,
                            total=total,
                            product_name=name,
                        )
                    )

                def on_checkpoint(current_products: list[dict]) -> None:
                    path = self.checkpoint_store.save(
                        request.brand_id,
                        category_name,
                        url,
                        current_products,
                    )
                    emit(
                        CrawlEvent(
                            EventKind.CHECKPOINT_SAVED,
                            f"중단 복구 지점을 저장했습니다: {path.name}",
                            category=category_name,
                        )
                    )

                products, result.detail_failures = scraper.enrich_with_details(
                    products,
                    on_progress=on_progress,
                    on_checkpoint=on_checkpoint,
                )
                # Persist the tail when product count is not a checkpoint multiple.
                self.checkpoint_store.save(request.brand_id, category_name, url, products)

            records = [ProductRecord.from_mapping(product) for product in products]
            incomplete_scroll = bool(getattr(scraper, "last_scroll_note", ""))
            detail_requested = bool(scraping_settings.get("fetch_detail", False) and products)
            incomplete_detail_count = (
                sum(product.get("_detail_status") != "complete" for product in products)
                if detail_requested
                else 0
            )
            result.incomplete_detail_count = incomplete_detail_count
            quality = evaluate_quality(
                records,
                previous_count=len(existing_records),
                previous_identities=(record.identity for record in existing_records),
                incomplete_scroll=incomplete_scroll,
                incomplete_detail_count=incomplete_detail_count,
                expected_category=category_name,
            )
            result.quality_messages = [
                _issue_text(issue) for issue in getattr(quality, "issues", [])
            ]
            if incomplete_scroll:
                result.warnings.append(scraper.last_scroll_note)

            mode = WriteMode.coerce(request.write_mode)
            non_overridable_codes = {
                QualityIssueCode.EMPTY_RESULT,
                QualityIssueCode.MISSING_NAME,
                QualityIssueCode.MISSING_CATEGORY,
                QualityIssueCode.CATEGORY_MISMATCH,
                QualityIssueCode.MISSING_IDENTITY,
                QualityIssueCode.DUPLICATE_IDENTITY,
                QualityIssueCode.INVALID_URL,
            }
            if mode == WriteMode.OVERWRITE:
                non_overridable_codes.update(
                    {
                        QualityIssueCode.INCOMPLETE_DETAILS,
                        QualityIssueCode.EXCESSIVE_MISSING_PRICE,
                    }
                )
            non_overridable_issues = [
                issue for issue in quality.issues if issue.code in non_overridable_codes
            ]
            if non_overridable_issues:
                result.status = "blocked"
                result.message = "우회할 수 없는 품질 검증에 실패해 저장하지 않았습니다."
                emit(
                    CrawlEvent(
                        EventKind.CATEGORY_BLOCKED,
                        result.message,
                        category=category_name,
                    )
                )
                return result
            if mode == WriteMode.OVERWRITE and not quality.can_overwrite and not request.allow_unsafe_overwrite:
                result.status = "blocked"
                result.message = "품질 보호 장치가 기존 데이터 교체를 차단했습니다."
                emit(
                    CrawlEvent(
                        EventKind.CATEGORY_BLOCKED,
                        result.message,
                        category=category_name,
                    )
                )
                return result

            save_result = product_store.save_category(
                category_name,
                records,
                mode,
                quality_report=quality,
                allow_unsafe_overwrite=request.allow_unsafe_overwrite,
            )
            result.saved_count = int(
                getattr(save_result, "written_count", getattr(save_result, "saved_count", len(records)))
            )
            result.message = str(getattr(save_result, "message", "저장 완료"))
            result.status = "success"
            if request.brand_id == "lv":
                result.collected_references = [r.reference for r in records if r.reference]
            result.warnings.extend(str(item) for item in getattr(save_result, "warnings", ()))

            detail_complete = (
                detail_requested
                and incomplete_detail_count == 0
            )
            if detail_requested and result.detail_failures != incomplete_detail_count:
                mismatch_warning = (
                    "스크래퍼 실패 집계와 상품 상세 상태가 다릅니다: "
                    f"실패 집계 {result.detail_failures}건, 미완료 상태 {incomplete_detail_count}건"
                )
                result.warnings.append(mismatch_warning)
                emit(
                    CrawlEvent(
                        EventKind.WARNING,
                        mismatch_warning,
                        category=category_name,
                    )
                )
            if detail_complete:
                try:
                    self.checkpoint_store.clear(request.brand_id, category_name)
                except Exception as exc:
                    # Product rows are already committed. Cleanup failure must
                    # not turn a successful save into an error and invite an
                    # unsafe APPEND retry.
                    logger.warning("checkpoint cleanup failed", exc_info=True)
                    warning = f"저장은 완료됐지만 체크포인트 정리에 실패했습니다: {exc}"
                    result.warnings.append(warning)
                    emit(CrawlEvent(EventKind.WARNING, warning, category=category_name))
            elif detail_requested:
                result.status = "partial"
                warning = (
                    f"상세 수집 미완료 {incomplete_detail_count}건은 다음 실행에서 재시도합니다."
                )
                result.warnings.append(warning)
                emit(CrawlEvent(EventKind.WARNING, warning, category=category_name))
            sudden_drop = any(
                issue.code == QualityIssueCode.SUDDEN_DROP for issue in quality.issues
            )
            if result.status == "success" and sudden_drop:
                result.status = "partial"
                warning = (
                    "기존 대비 수집 상품 수가 급감해 결과를 부분 완료로 표시합니다. "
                    "브랜드 페이지와 선택자 상태를 확인하세요."
                )
                result.warnings.append(warning)
                emit(CrawlEvent(EventKind.WARNING, warning, category=category_name))
            if result.status == "success" and incomplete_scroll:
                result.status = "partial"
            emit(
                CrawlEvent(
                    EventKind.CATEGORY_COMPLETE,
                    f"{category_name}: {result.saved_count}개 저장 완료",
                    category=category_name,
                )
            )
            return result
        except Exception as exc:
            logger.exception(
                "category crawl failed for brand=%s category=%s",
                request.brand_id,
                category_name,
            )
            result.status = "error"
            result.access_denied = isinstance(exc, SiteAccessDenied)
            result.message = str(exc)
            result.errors.append(str(exc))
            emit(
                CrawlEvent(
                    EventKind.CATEGORY_FAILED,
                    f"{category_name} 실패: {exc}",
                    category=category_name,
                )
            )
            return result
