"""Dior product and boutique-stock GraphQL client."""

from __future__ import annotations

import re
import time

import requests


_BASE_ENDPOINT = "https://api-fashion.dior.com/graph"
_HEADERS = {
    "content-type": "application/json",
    "accept": "*/*",
    "x-dior-locale": "ko_kr",
    "x-dior-universe": "couture",
    "x-checkout-authentication-type": "SLAS",
    "apollographql-client-name": "Newlook Couture Catalog V2 K8S",
    "apollographql-client-version": "5.418.0-git25ffc045.hotfix",
    "origin": "https://www.dior.com",
    "referer": "https://www.dior.com/",
    "user-agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/148.0.0.0 Safari/537.36"
    ),
}

_BOUTIQUE_QUERY = (
    "query GetBoutiqueStocks($id: String!) "
    "{ product: getProduct(id: $id) "
    "{ variations { sku boutiqueStocks { status boutique { name } } } } }"
)

_DETAIL_QUERY = (
    "query GetProductDetail($id: String!) "
    "{ product: getProduct(id: $id) "
    "{ subtitle description sizeAndFit characteristics "
    "variations { sizeLabel title } } }"
)

_MAX_ATTEMPTS = 3
_INITIAL_BACKOFF_SECONDS = 0.5
_RETRYABLE_HTTP_STATUSES = {408, 425, 429, 500, 502, 503, 504}
_RETRYABLE_GRAPHQL_CODES = {
    "INTERNAL_SERVER_ERROR",
    "SERVICE_UNAVAILABLE",
    "GATEWAY_TIMEOUT",
    "TIMEOUT",
    "THROTTLED",
    "TOO_MANY_REQUESTS",
}


class DiorAPIError(RuntimeError):
    """Base error for failures that must not be interpreted as no stock."""


class DiorGraphQLError(DiorAPIError):
    """The endpoint returned a GraphQL ``errors`` payload."""


class DiorProductNotFoundError(DiorAPIError):
    """The request succeeded but the response did not contain a product."""


def _summarize_graphql_errors(errors: object) -> str:
    if not isinstance(errors, list):
        errors = [errors]
    messages: list[str] = []
    for error in errors[:3]:
        if isinstance(error, dict):
            extensions = error.get("extensions") or {}
            message = error.get("message") or (
                extensions.get("code") if isinstance(extensions, dict) else None
            )
        else:
            message = error
        clean = re.sub(r"\s+", " ", str(message or "알 수 없는 GraphQL 오류")).strip()
        if clean:
            messages.append(clean)
    return "; ".join(messages) or "알 수 없는 GraphQL 오류"


def _graphql_error_is_retryable(errors: object) -> bool:
    if not isinstance(errors, list):
        return False
    codes = {
        str((error.get("extensions") or {}).get("code") or "").upper()
        for error in errors
        if isinstance(error, dict)
    }
    return bool(codes & _RETRYABLE_GRAPHQL_CODES)


def _request_error_is_retryable(exc: requests.RequestException) -> bool:
    response = getattr(exc, "response", None)
    status_code = getattr(response, "status_code", None)
    # Connection and timeout failures do not have an HTTP response.
    return status_code is None or status_code in _RETRYABLE_HTTP_STATUSES


def _sleep_before_retry(attempt: int) -> None:
    """Sleep 0.5s, 1s between attempts (patchable in unit tests)."""
    time.sleep(_INITIAL_BACKOFF_SECONDS * (2 ** (attempt - 1)))


def _post(operation_name: str, variables: dict, query: str) -> dict:
    """POST GraphQL with bounded retry for transient failures."""
    body = {"operationName": operation_name, "variables": variables, "query": query}
    last_error: DiorAPIError | None = None

    for attempt in range(1, _MAX_ATTEMPTS + 1):
        retryable = False
        try:
            resp = requests.post(
                f"{_BASE_ENDPOINT}?{operation_name}",
                headers=_HEADERS,
                json=body,
                timeout=15,
            )
            resp.raise_for_status()
            try:
                payload = resp.json()
            except ValueError as exc:
                last_error = DiorAPIError(f"응답 파싱 실패: {exc}")
                retryable = True
            else:
                if not isinstance(payload, dict):
                    last_error = DiorAPIError("응답 파싱 실패: JSON 객체가 아닙니다")
                    retryable = True
                elif payload.get("errors"):
                    errors = payload["errors"]
                    last_error = DiorGraphQLError(
                        f"GraphQL API 오류: {_summarize_graphql_errors(errors)}"
                    )
                    retryable = _graphql_error_is_retryable(errors)
                else:
                    return payload
        except requests.RequestException as exc:
            last_error = DiorAPIError(f"API 요청 실패: {exc}")
            retryable = _request_error_is_retryable(exc)

        if not retryable or attempt >= _MAX_ATTEMPTS:
            assert last_error is not None
            raise last_error
        _sleep_before_retry(attempt)

    # The loop always returns or raises. This keeps type checkers honest.
    raise DiorAPIError("API 요청 실패")


def _product_from_response(data: dict, code: str) -> dict:
    response_data = data.get("data")
    product = response_data.get("product") if isinstance(response_data, dict) else None
    if not isinstance(product, dict) or not product:
        raise DiorProductNotFoundError(f"상품 데이터 없음: {code}")
    return product


def _parse_stores_from_variations(variations: list) -> list[str]:
    stores: list[str] = []
    for variation in variations:
        if not isinstance(variation, dict):
            raise DiorAPIError("API 응답 형식 오류(variation)")
        boutique_stocks = variation.get("boutiqueStocks") or []
        if not isinstance(boutique_stocks, list):
            raise DiorAPIError("API 응답 형식 오류(boutiqueStocks)")
        for boutique_stock in boutique_stocks:
            if not isinstance(boutique_stock, dict):
                raise DiorAPIError("API 응답 형식 오류(boutiqueStock)")
            boutique = boutique_stock.get("boutique") or {}
            name = boutique.get("name", "") if isinstance(boutique, dict) else ""
            if _status_has_stock(boutique_stock.get("status")) and name and name not in stores:
                stores.append(name)
    return stores


def _status_has_stock(status: object) -> bool:
    """Interpret known Dior status values without trusting arbitrary strings."""
    if status is None:
        return False
    if isinstance(status, bool):
        return status
    if isinstance(status, (int, float)):
        return status > 0
    normalized = re.sub(r"[\s_-]+", "", str(status)).casefold()
    if normalized in {"true", "available", "instock", "yes", "y", "1"}:
        return True
    if normalized in {"", "false", "unavailable", "outofstock", "no", "n", "0"}:
        return False
    raise DiorAPIError(f"알 수 없는 재고 상태: {status}")


def fetch_stores_with_stock_via_driver(driver, code: str) -> list[str]:
    """Dior GraphQL API로 재고 보유 매장을 조회합니다.

    ``driver`` is kept for a shared LV/Dior call signature but is not used.
    A missing product or GraphQL error raises :class:`DiorAPIError`; it is never
    silently converted to an empty ("재고없음") result.
    """
    data = _post("GetBoutiqueStocks", {"id": code}, _BOUTIQUE_QUERY)
    product = _product_from_response(data, code)
    variations = product.get("variations") or []
    if not isinstance(variations, list):
        raise DiorAPIError(f"API 응답 형식 오류(variations): {code}")
    return _parse_stores_from_variations(variations)


def fetch_product_detail(code: str) -> dict:
    """Dior GraphQL API로 상품 상세 정보를 조회합니다.

    반환: ``{description, sizes, material, colors}``.
    """
    data = _post("GetProductDetail", {"id": code}, _DETAIL_QUERY)
    product = _product_from_response(data, code)

    variations = product.get("variations") or []
    if not isinstance(variations, list):
        raise DiorAPIError(f"API 응답 형식 오류(variations): {code}")

    # sizes: 원사이즈(U/TU) 제외한 sizeLabel → 없으면 sizeAndFit 첫 줄 치수
    size_labels = [
        label
        for variation in variations
        if isinstance(variation, dict)
        if (label := (variation.get("sizeLabel") or variation.get("title") or ""))
        not in ("", "U", "TU")
    ]
    if size_labels:
        sizes = ", ".join(dict.fromkeys(size_labels))
    else:
        size_and_fit = str(product.get("sizeAndFit") or "").strip()
        first_line = size_and_fit.split("\r\n")[0].split("\n")[0].strip()
        if first_line.startswith("크기:"):
            first_line = first_line.removeprefix("크기:").strip()
        if "cm" in first_line:
            first_line = first_line[: first_line.index("cm") + 2].strip()
        sizes = first_line

    material = ""
    for item in (product.get("characteristics") or []):
        if isinstance(item, str) and item.startswith("주요 소재:"):
            material = item.removeprefix("주요 소재:").strip()
            break

    return {
        "description": product.get("description") or "",
        "sizes": sizes,
        "material": material,
        "colors": product.get("subtitle") or "",
    }
