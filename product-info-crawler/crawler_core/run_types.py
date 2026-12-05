from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Callable, Optional


class SiteAccessDenied(RuntimeError):
    """The site explicitly declined the request; stop the current session."""


def utc_now_text() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class EventKind(str, Enum):
    RUN_STARTED = "run_started"
    CATEGORY_STARTED = "category_started"
    LISTING_COMPLETE = "listing_complete"
    DETAIL_PROGRESS = "detail_progress"
    CHECKPOINT_SAVED = "checkpoint_saved"
    CATEGORY_COMPLETE = "category_complete"
    CATEGORY_BLOCKED = "category_blocked"
    CATEGORY_FAILED = "category_failed"
    RUN_FAILED = "run_failed"
    RUN_COMPLETE = "run_complete"
    INFO = "info"
    WARNING = "warning"


@dataclass(frozen=True)
class CrawlEvent:
    kind: EventKind
    message: str
    category: str = ""
    current: int = 0
    total: int = 0
    product_name: str = ""


EventHandler = Callable[[CrawlEvent], None]


@dataclass
class CrawlRequest:
    brand_id: str
    brand_name: str
    scraper_key: str
    config: dict
    selected_categories: list[str]
    write_mode: str = "upsert"
    resume_details: bool = True
    reuse_exported_details: bool = True
    allow_unsafe_overwrite: bool = False


@dataclass
class CategoryRunResult:
    category: str
    status: str
    parsed_count: int = 0
    saved_count: int = 0
    detail_failures: int = 0
    restored_from_checkpoint: int = 0
    reused_from_export: int = 0
    message: str = ""
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    quality_messages: list[str] = field(default_factory=list)
    incomplete_detail_count: int = 0
    access_denied: bool = False
    collected_references: list[str] = field(default_factory=list)

    @property
    def succeeded(self) -> bool:
        return self.status == "success"

    @property
    def saved_successfully(self) -> bool:
        return self.status in {"success", "partial"}


@dataclass
class CrawlRunSummary:
    brand_id: str
    brand_name: str
    output_location: str
    started_at: str = field(default_factory=utc_now_text)
    finished_at: str = ""
    categories: list[CategoryRunResult] = field(default_factory=list)
    fatal_error: Optional[str] = None
    event_errors: list[str] = field(default_factory=list)

    @property
    def success_count(self) -> int:
        return sum(1 for result in self.categories if result.status == "success")

    @property
    def partial_count(self) -> int:
        return sum(1 for result in self.categories if result.status == "partial")

    @property
    def blocked_count(self) -> int:
        return sum(1 for result in self.categories if result.status == "blocked")

    @property
    def failure_count(self) -> int:
        return sum(1 for result in self.categories if result.status == "error")

    @property
    def saved_count(self) -> int:
        return sum(result.saved_count for result in self.categories)

    def finish(self) -> None:
        self.finished_at = utc_now_text()
