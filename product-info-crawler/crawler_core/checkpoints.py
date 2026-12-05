from __future__ import annotations

import hashlib
import json
import os
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

from crawler_core.locks import LockUnavailableError, advisory_file_lock


CHECKPOINT_VERSION = 1


class ConcurrentRunError(RuntimeError):
    pass


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _safe_key(value: str) -> str:
    readable = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in value).strip("_")
    digest = hashlib.sha1(value.encode("utf-8")).hexdigest()[:10]
    return f"{readable[:40] or 'item'}-{digest}"


def product_identity(product: dict) -> str:
    reference = str(product.get("reference") or "").strip()
    if reference:
        return f"ref:{reference}"
    url = str(product.get("url") or "").strip()
    return f"url:{url}" if url else ""


@dataclass(frozen=True)
class CrawlCheckpoint:
    brand_id: str
    category_name: str
    category_url: str
    products: list[dict]
    completed_identities: frozenset[str]
    saved_at: str

    def completed_product_map(self) -> dict[str, dict]:
        result: dict[str, dict] = {}
        for product in self.products:
            identity = product_identity(product)
            if identity and identity in self.completed_identities:
                result[identity] = product
        return result


class CheckpointStore:
    """Crash-safe JSON checkpoints for long-running detail collection.

    Checkpoints are deliberately separate from the final Excel/Sheets output. A
    half-finished crawl can therefore be resumed without exposing partial data as
    a successful export or repeatedly rewriting the user's workbook.
    """

    def __init__(self, root: Path):
        self.root = Path(root)

    def path_for(self, brand_id: str, category_name: str) -> Path:
        return self.root / _safe_key(brand_id) / f"{_safe_key(category_name)}.json"

    def save(
        self,
        brand_id: str,
        category_name: str,
        category_url: str,
        products: Iterable[dict],
    ) -> Path:
        path = self.path_for(brand_id, category_name)
        path.parent.mkdir(parents=True, exist_ok=True)

        serializable_products: list[dict] = []
        completed: list[str] = []
        for product in products:
            row = dict(product)
            serializable_products.append(row)
            status = str(row.get("_detail_status") or "").strip().casefold()
            # A later image/download failure can coexist with a stale
            # ``_detail_done`` marker.  Explicit failure always wins.
            if status == "complete" or (
                row.get("_detail_done") and status not in {"failed", "pending"}
            ):
                identity = product_identity(row)
                if identity:
                    completed.append(identity)

        payload = {
            "version": CHECKPOINT_VERSION,
            "brand_id": brand_id,
            "category_name": category_name,
            "category_url": category_url,
            "saved_at": _utc_now(),
            "completed_identities": sorted(set(completed)),
            "products": serializable_products,
        }

        try:
            save_lock_path = path.with_suffix(".save.lock")
            with advisory_file_lock(save_lock_path, timeout_sec=5):
                descriptor, raw_temp_path = tempfile.mkstemp(
                    prefix=f".{path.name}.",
                    suffix=".tmp",
                    dir=path.parent,
                )
                os.close(descriptor)
                temp_path = Path(raw_temp_path)
                try:
                    with temp_path.open("w", encoding="utf-8") as checkpoint_file:
                        json.dump(
                            payload,
                            checkpoint_file,
                            ensure_ascii=False,
                            indent=2,
                            default=str,
                        )
                        checkpoint_file.flush()
                        os.fsync(checkpoint_file.fileno())
                    os.replace(temp_path, path)
                finally:
                    if temp_path.exists():
                        temp_path.unlink()
        except LockUnavailableError as exc:
            raise ConcurrentRunError(
                f"체크포인트 저장이 지연되고 있습니다: {category_name}"
            ) from exc
        return path

    @contextmanager
    def category_lock(self, brand_id: str, category_name: str):
        lock_path = self.path_for(brand_id, category_name).with_suffix(".run.lock")
        try:
            with advisory_file_lock(lock_path):
                yield
        except LockUnavailableError as exc:
            raise ConcurrentRunError(
                f"이미 실행 중인 카테고리입니다: {category_name}"
            ) from exc

    def load(
        self,
        brand_id: str,
        category_name: str,
        category_url: Optional[str] = None,
    ) -> Optional[CrawlCheckpoint]:
        path = self.path_for(brand_id, category_name)
        if not path.exists():
            return None

        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, TypeError):
            return None

        if not isinstance(payload, dict):
            return None
        if payload.get("version") != CHECKPOINT_VERSION:
            return None
        if payload.get("brand_id") != brand_id or payload.get("category_name") != category_name:
            return None
        stored_url = str(payload.get("category_url") or "")
        if category_url is not None and stored_url != category_url:
            return None
        products = payload.get("products")
        if not isinstance(products, list) or not all(isinstance(item, dict) for item in products):
            return None

        completed = payload.get("completed_identities") or []
        if not isinstance(completed, list) or not all(
            isinstance(item, str) for item in completed
        ):
            return None
        return CrawlCheckpoint(
            brand_id=brand_id,
            category_name=category_name,
            category_url=stored_url,
            products=products,
            completed_identities=frozenset(str(item) for item in completed if item),
            saved_at=str(payload.get("saved_at") or ""),
        )

    def restore_completed(
        self,
        brand_id: str,
        category_name: str,
        category_url: str,
        current_products: list[dict],
    ) -> int:
        checkpoint = self.load(brand_id, category_name, category_url)
        if checkpoint is None:
            return 0

        completed = checkpoint.completed_product_map()
        previous_by_identity = {
            product_identity(previous): previous
            for previous in checkpoint.products
            if product_identity(previous)
        }
        restored = 0
        for product in current_products:
            identity = product_identity(product)
            previous = completed.get(identity)
            if not previous:
                # Preserve the fact that this identity was explicitly pending
                # or failed.  The runner uses it to avoid treating stale export
                # details as proof that the current attempt completed.
                previous_attempt = previous_by_identity.get(identity)
                if previous_attempt is not None:
                    previous_status = str(
                        previous_attempt.get("_detail_status") or "pending"
                    ).strip().casefold()
                    product["_detail_status"] = (
                        "failed" if previous_status == "failed" else "pending"
                    )
                    product.pop("_detail_done", None)
                    if previous_attempt.get("_detail_error"):
                        product["_detail_error"] = previous_attempt["_detail_error"]
                continue
            for key, value in previous.items():
                if key.startswith("_") or key in {"name", "category", "price", "url", "reference"}:
                    continue
                if value not in (None, "", [], {}):
                    product[key] = value
            product["_detail_done"] = True
            product["_detail_status"] = "complete"
            restored += 1
        return restored

    def clear(self, brand_id: str, category_name: str) -> None:
        path = self.path_for(brand_id, category_name)
        if path.exists():
            path.unlink()
        parent = path.parent
        if parent.exists() and not any(parent.iterdir()):
            parent.rmdir()

    def list_checkpoints(self) -> list[CrawlCheckpoint]:
        if not self.root.exists():
            return []
        checkpoints: list[CrawlCheckpoint] = []
        for path in sorted(self.root.glob("*/*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                checkpoint = self.load(
                    str(payload.get("brand_id") or ""),
                    str(payload.get("category_name") or ""),
                )
            except (OSError, json.JSONDecodeError, TypeError, AttributeError):
                checkpoint = None
            if checkpoint is not None:
                checkpoints.append(checkpoint)
        return checkpoints
