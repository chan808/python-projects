from __future__ import annotations

import math
import time
from contextlib import AbstractContextManager
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from crawler_core.browser import managed_driver
from crawler_core.capabilities import InventoryProvider, get_inventory_provider
from crawler_core.logging_utils import get_logger
from crawler_core.locks import LockUnavailableError, advisory_file_lock
from crawler_core.run_types import CrawlEvent, EventHandler, EventKind, SiteAccessDenied, utc_now_text
from utils.stock_excel import (
    get_stock_excel_path,
    load_processed_category_skus,
    load_skus_from_main_excel,
    save_stock_results,
)


logger = get_logger()
DriverContextFactory = Callable[[dict, bool], AbstractContextManager]
ProviderResolver = Callable[[str], Optional[InventoryProvider]]


def load_inventory_tasks(excel_path, sheets, brand_id, selected_references=None):
    items = load_skus_from_main_excel(excel_path, sheets, brand_id=brand_id)
    seen = set()
    tasks = []
    for item in items:
        sheet, sku = item["category"], item["reference"]
        if selected_references is not None and sku not in selected_references.get(sheet, ()):
            continue
        if (sheet, sku) not in seen:
            seen.add((sheet, sku))
            tasks.append(item)
    return tasks


@dataclass
class InventoryRequest:
    brand_id: str
    config: dict
    main_excel_path: Path
    selected_sheets: list[str]
    delay_sec: float = 1.0
    force_refresh: bool = True
    checkpoint_interval: int = 10
    max_attempts: int = 2
    selected_references: Optional[dict[str, set[str]]] = None


@dataclass
class InventoryRunSummary:
    brand_id: str
    output_path: Path
    total_count: int = 0
    skipped_count: int = 0
    success_count: int = 0
    failure_count: int = 0
    persisted_count: int = 0
    started_at: str = field(default_factory=utc_now_text)
    finished_at: str = ""
    fatal_error: Optional[str] = None
    sample_errors: list[str] = field(default_factory=list)
    event_errors: list[str] = field(default_factory=list)

    def finish(self) -> None:
        self.finished_at = utc_now_text()


class InventoryRunner:
    def __init__(
        self,
        *,
        driver_context_factory: DriverContextFactory = managed_driver,
        provider_resolver: ProviderResolver = get_inventory_provider,
        sleep_fn: Callable[[float], None] = time.sleep,
    ):
        self.driver_context_factory = driver_context_factory
        self.provider_resolver = provider_resolver
        self.sleep_fn = sleep_fn

    def run(
        self,
        request: InventoryRequest,
        on_event: Optional[EventHandler] = None,
    ) -> InventoryRunSummary:
        event_handler = on_event or (lambda _: None)
        try:
            main_excel_path = Path(request.main_excel_path)
        except (TypeError, ValueError):
            main_excel_path = Path("invalid.xlsx")
        stock_path = get_stock_excel_path(main_excel_path)
        summary = InventoryRunSummary(request.brand_id, stock_path)

        def emit(event: CrawlEvent) -> None:
            try:
                event_handler(event)
            except Exception as exc:
                logger.warning(
                    "inventory event handler failed: kind=%s: %s",
                    event.kind,
                    exc,
                    exc_info=True,
                )
                if len(summary.event_errors) < 5:
                    summary.event_errors.append(f"{event.kind.value}: {exc}")

        try:
            request = self._validated_request(request)
            run_lock_path = stock_path.with_name(
                f".{stock_path.name}.inventory-run.lock"
            )
            try:
                with advisory_file_lock(run_lock_path):
                    already_complete = self._run_locked(
                        request,
                        stock_path,
                        summary,
                        emit,
                    )
            except LockUnavailableError as exc:
                raise PermissionError(
                    "다른 창에서 같은 브랜드의 재고 확인이 이미 실행 중입니다: "
                    f"{stock_path.name}"
                ) from exc

            if already_complete:
                summary.finish()
                emit(CrawlEvent(EventKind.RUN_COMPLETE, "모든 상품이 이미 처리되었습니다."))
                return summary
        except Exception as exc:
            logger.exception("inventory run failed for brand=%s", request.brand_id)
            summary.fatal_error = str(exc)
            emit(CrawlEvent(EventKind.RUN_FAILED, f"재고 확인 실패: {exc}"))

        summary.finish()
        emit(
            CrawlEvent(
                EventKind.RUN_COMPLETE,
                (
                    f"재고 확인 실패: {summary.fatal_error}"
                    if summary.fatal_error
                    else f"재고 확인 완료: 성공 {summary.success_count}, "
                    f"실패 {summary.failure_count}, 파일 반영 {summary.persisted_count}"
                ),
            )
        )
        return summary

    def _run_locked(
        self,
        request: InventoryRequest,
        stock_path: Path,
        summary: InventoryRunSummary,
        emit: Callable[[CrawlEvent], None],
    ) -> bool:
        """Run the complete read/fetch/checkpoint cycle under one file lock."""

        provider = self.provider_resolver(request.brand_id)
        if provider is None:
            raise ValueError(f"재고 확인을 지원하지 않는 브랜드입니다: {request.brand_id}")

        tasks = load_inventory_tasks(request.main_excel_path, request.selected_sheets, request.brand_id,
                                     request.selected_references)
        summary.total_count = len(tasks)
        if not tasks:
            raise ValueError("선택한 시트에 레퍼런스가 있는 상품이 없습니다.")

        processed = load_processed_category_skus(
            stock_path,
            force_refresh=request.force_refresh,
        )
        remaining = [
            task
            for task in tasks
            if (str(task.get("category") or ""), str(task.get("reference") or ""))
            not in processed
        ]
        summary.skipped_count = len(tasks) - len(remaining)
        if not remaining:
            return True

        emit(
            CrawlEvent(
                EventKind.RUN_STARTED,
                f"재고 확인 {len(remaining)}개를 시작합니다.",
                total=len(remaining),
            )
        )
        with self.driver_context_factory(request.config, provider.needs_browser) as driver:
            results = self._collect(request, provider, driver, remaining, summary, emit)
            save_stock_results(stock_path, results)
            summary.persisted_count = len(results)
        return False

    @staticmethod
    def _validated_request(request: InventoryRequest) -> InventoryRequest:
        if not isinstance(request.config, dict):
            raise ValueError("브랜드 설정은 객체여야 합니다.")
        if not isinstance(request.selected_sheets, list) or not request.selected_sheets:
            raise ValueError("확인할 카테고리 시트를 하나 이상 선택하세요.")
        if any(
            not isinstance(name, str) or not name.strip()
            for name in request.selected_sheets
        ):
            raise ValueError("선택 시트 이름은 비어 있지 않은 문자열이어야 합니다.")
        if len(set(request.selected_sheets)) != len(request.selected_sheets):
            raise ValueError("선택 시트에 중복이 있습니다.")
        if (
            isinstance(request.delay_sec, bool)
            or not isinstance(request.delay_sec, (int, float))
            or not math.isfinite(request.delay_sec)
            or request.delay_sec < 0
        ):
            raise ValueError("상품 간 요청 간격은 0 이상의 숫자여야 합니다.")
        for field_name, value in (
            ("checkpoint_interval", request.checkpoint_interval),
            ("max_attempts", request.max_attempts),
        ):
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise ValueError(f"{field_name}은 0보다 큰 정수여야 합니다.")
        if not isinstance(request.force_refresh, bool):
            raise ValueError("force_refresh는 true 또는 false여야 합니다.")

        main_excel_path = Path(request.main_excel_path)
        if not main_excel_path.is_file():
            raise FileNotFoundError(f"상품 Excel을 찾을 수 없습니다: {main_excel_path}")
        return replace(request, main_excel_path=main_excel_path)

    def _collect(self, request, provider, driver, tasks, summary, emit) -> list[dict]:
        results: list[dict] = []
        interval = max(1, int(request.checkpoint_interval))
        total = len(tasks)

        for index, task in enumerate(tasks, start=1):
            if index > 1 and request.delay_sec > 0:
                self.sleep_fn(request.delay_sec)
            emit(
                CrawlEvent(
                    EventKind.DETAIL_PROGRESS,
                    f"재고 {index}/{total}: {task['reference']}",
                    category=str(task.get("category") or ""),
                    current=index,
                    total=total,
                    product_name=str(task.get("name") or ""),
                )
            )

            try:
                stores = self._fetch_with_retry(
                    provider,
                    driver,
                    str(task["reference"]),
                    1 if provider.manages_retries else max(1, int(request.max_attempts)),
                )
                results.append(
                    {
                        **task,
                        "stores": stores,
                        "checked_at": datetime.now().astimezone(),
                    }
                )
                summary.success_count += 1
            except Exception as exc:
                message = str(exc)
                results.append(
                    {
                        **task,
                        "stores": [],
                        "error": message,
                        "checked_at": datetime.now().astimezone(),
                    }
                )
                summary.failure_count += 1
                if len(summary.sample_errors) < 3:
                    summary.sample_errors.append(message)
                if isinstance(exc, SiteAccessDenied):
                    save_stock_results(summary.output_path, results)
                    summary.persisted_count = len(results)
                    raise

            if index % interval == 0:
                save_stock_results(summary.output_path, results)
                summary.persisted_count = len(results)
                emit(
                    CrawlEvent(
                        EventKind.CHECKPOINT_SAVED,
                        f"재고 결과 {index}개를 안전 저장했습니다.",
                        current=index,
                        total=total,
                    )
                )

        return results

    def _fetch_with_retry(
        self,
        provider: InventoryProvider,
        driver,
        reference: str,
        max_attempts: int,
    ) -> list[str]:
        last_error: Optional[Exception] = None
        for attempt in range(1, max_attempts + 1):
            try:
                stores = provider.fetch(driver, reference)
                if not isinstance(stores, list):
                    raise TypeError("재고 제공자는 매장명 문자열 목록을 반환해야 합니다.")
                if any(not isinstance(store, str) or not store.strip() for store in stores):
                    raise TypeError("재고 매장명은 비어 있지 않은 문자열이어야 합니다.")
                return list(dict.fromkeys(store.strip() for store in stores))
            except SiteAccessDenied:
                raise
            except Exception as exc:
                last_error = exc
                if attempt < max_attempts:
                    self.sleep_fn(float(attempt))
        assert last_error is not None
        raise last_error
