import json
import random
import re
import time
from pathlib import Path
from typing import Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from utils.debug_helper import save_html_snapshot
from crawler_core.run_types import SiteAccessDenied
from utils.helper import parse_price, parse_price_value, scroll_until_lazy_content_loaded


class BaseScraper:
    BASE_URL = ""
    requires_driver = True
    stop_on_detail_access_denied = False

    def __init__(self, driver: Optional[webdriver.Chrome], config: dict):
        self.driver = driver
        self.config = config
        self._detail_diag_count = 0
        self.last_scroll_note = ""  # 스크롤이 끝까지 못 간 경우 UI에 표시할 경고

    # ── 템플릿 메서드 (Dior / LV 공통 플로우) ──────────────────────────────────
    # Bottega / Celine 등 다른 플로우가 필요한 스크레이퍼는 이 메서드를 통째로 오버라이드합니다.

    def parse_category(self, category_name: str, url: str) -> list[dict]:
        scraping_settings = self.config.get("scraping_settings", {})

        self._before_navigate(scraping_settings)
        self.driver.get(url)

        try:
            WebDriverWait(self.driver, scraping_settings.get("initial_wait_sec", 20)).until(
                EC.presence_of_element_located((By.TAG_NAME, "body"))
            )
            self._wait_for_content(scraping_settings)
        except SiteAccessDenied:
            raise
        except Exception:
            html = self.driver.page_source
            self._check_html_or_raise(category_name, html, [])
            return []

        self._dismiss_known_popups(scraping_settings)
        time.sleep(random.uniform(1.0, 2.0))

        scroll_result = self._scroll_for_lazy_content(scraping_settings)
        time.sleep(2)

        html = self.driver.page_source
        block_reason = self._detect_block_reason(html)
        if block_reason:
            snapshot_path = self._save_snapshot(category_name, html, block_reason)
            raise SiteAccessDenied(f"차단 페이지가 감지되었습니다 ({block_reason}): {snapshot_path}")

        products = self._extract_loaded_category(html, category_name, url)

        max_products = int(scraping_settings.get("max_products_per_category", 0))
        if max_products > 0 and len(products) > max_products:
            products = products[:max_products]
            self.last_scroll_note = ""  # 상한에 걸려 끝까지 안 내려간 것은 정상

        if not products:
            current_url = self.driver.current_url if self.driver else url
            reason = "no_products_with_placeholders" if scroll_result["placeholder_count"] > 0 else "no_products"
            snapshot_path = self._save_snapshot(category_name, html, reason)
            raise RuntimeError(
                f"상품을 찾지 못했습니다.\n"
                f"  목표 URL: {url}\n"
                f"  실제 URL: {current_url}\n"
                f"  HTML 저장: {snapshot_path}"
            )

        return products

    def _extract_loaded_category(self, html, category_name, expected_url):
        return self.extract_products_from_html(html, category_name, expected_url)

    def _scroll_for_lazy_content(self, scraping_settings: dict) -> dict:
        selectors = self.config["selectors"]
        result = scroll_until_lazy_content_loaded(
            self.driver,
            pause_time=float(scraping_settings.get("scroll_pause_time", 3.0)),
            product_card_selector=selectors["product_card"],
            placeholder_selector=selectors.get("lazy_placeholder", ""),
            max_loops=int(scraping_settings.get("max_scroll_loops", 20)),
            max_placeholder_retries=int(scraping_settings.get("max_placeholder_retries", 3)),
            max_seconds=float(scraping_settings.get("max_scroll_seconds", 300.0)),
        )
        if not result["reached_end"]:
            self.last_scroll_note = (
                f"스크롤이 끝까지 도달하지 못했습니다 ({result['loops']}회 시도). "
                f"상품이 더 남아 있을 수 있으니 max_scroll_loops / max_scroll_seconds를 늘리세요."
            )
        return result

    def _before_navigate(self, scraping_settings: dict) -> None:
        """Hook: 페이지 이동 직전 처리. 필요한 스크레이퍼에서 오버라이드."""
        pass

    def _wait_for_content(self, scraping_settings: dict) -> None:
        """Hook: <body> 감지 후 실제 콘텐츠가 렌더링될 때까지 추가 대기.
        기본값은 단순 sleep. 브랜드별로 더 정확한 조건으로 오버라이드합니다."""
        time.sleep(random.uniform(2.0, 5.0))

    def extract_products_from_html(self, html: str, category_name: str, category_url: str) -> list[dict]:
        """기본 구현: config["selectors"]만으로 카드를 훑습니다.
        카드 구조가 특수한 브랜드만 오버라이드합니다."""
        return self._extract_products_by_selectors(html, category_name, category_url)

    def _extract_products_by_selectors(self, html: str, category_name: str, category_url: str) -> list[dict]:
        selectors = self.config["selectors"]
        color_selector = selectors.get("colors", "")
        soup = BeautifulSoup(html, "html.parser")

        products = []
        for card in soup.select(selectors["product_card"]):
            name_tag = card.select_one(selectors["name"])
            name = name_tag.get_text(strip=True) if name_tag else ""
            if not name:
                continue

            link_tag = card.select_one(selectors["link"])
            href = link_tag.get("href", "") if link_tag else ""
            url = urljoin(category_url or self.BASE_URL, href) if href else ""

            price_tag = card.select_one(selectors["price"])
            color_tag = card.select_one(color_selector) if color_selector else None

            products.append({
                "category": category_name,
                "name": name,
                "price": parse_price(price_tag) if price_tag else None,
                "url": url,
                "reference": self._resolve_reference(card, link_tag, url),
                "colors": color_tag.get_text(strip=True) if color_tag else "",
                "material": "",
            })

        return self._deduplicate_by_url(products)

    _REFERENCE_ATTRS = ("data-pid", "data-sku", "data-id", "id")

    def _resolve_reference(self, card, link_tag, url: str) -> str:
        """config["reference"] 규칙으로 SKU를 뽑습니다. 규칙이 없으면 빈 문자열.

        {"source": "attr", "attrs": ["data-pid"]}
        {"source": "regex", "target": "url" | "card" | "any", "pattern": "-p-([A-Z0-9]+)$"}
        """
        rule = self.config.get("reference") or {}
        source = rule.get("source", "")

        if source == "attr":
            for attr in rule.get("attrs") or self._REFERENCE_ATTRS:
                for node in (card, link_tag):
                    value = node.get(attr, "") if node is not None else ""
                    if value:
                        return value.strip()
            return ""

        if source == "regex":
            pattern = re.compile(rule["pattern"])
            target = rule.get("target", "url")

            haystacks = [] if target == "card" else [url]
            if target in ("card", "any"):
                for node in (card, link_tag):
                    if node is not None:
                        haystacks += [node.get(attr, "") for attr in self._REFERENCE_ATTRS]
            if target == "any":
                img_tag = card.select_one("img")
                if img_tag:
                    haystacks += [img_tag.get("src", ""), img_tag.get("data-src", "")]

            for text in haystacks:
                match = pattern.search(text or "")
                if match:
                    return match.group(1 if match.groups() else 0)
            return ""

        return ""

    # ── 상세 페이지 보강 ──────────────────────────────────────────────────────

    def enrich_with_details(
        self,
        products: list[dict],
        on_progress: Optional[callable] = None,
        on_checkpoint: Optional[callable] = None,
    ) -> tuple[list[dict], int]:
        """
        fetch_detail이 true일 때 각 상품 URL을 방문해 상세 정보를 추가합니다.
        반환: (보강된 products, 실패 건수)

        on_progress(current, total, name) — 매 상품마다 호출
        on_checkpoint(products)           — N개마다 호출 (중간 저장용)
          checkpoint 저장 실패는 호출자에게 전달되어 안전하게 실행을 중단합니다.
        """
        scraping_settings = self.config.get("scraping_settings", {})
        if not scraping_settings.get("fetch_detail", False):
            return products, 0

        delay = float(scraping_settings.get("detail_page_delay_sec", 5.0))
        download_images = scraping_settings.get("download_images", False)
        checkpoint_interval = max(1, int(scraping_settings.get("detail_checkpoint_interval", 10)))
        brand_id = self.config.get("brand", {}).get("id", "unknown")
        fail_count = 0
        is_first_request = True

        for i, product in enumerate(products):
            if on_progress:
                on_progress(i + 1, len(products), product.get("name", ""))

            # 이전 실행에서 이미 수집된 상품은 건너뜀 (재시작 재개 전략)
            if product.get("_detail_done") and product.get("_detail_status") != "failed":
                product["_detail_status"] = "complete"
                continue

            url = product.get("url")
            if not url:
                product["_detail_status"] = "failed"
                product["_detail_error"] = "missing_product_url"
                product.pop("_detail_done", None)
                fail_count += 1
                continue

            if not is_first_request:
                time.sleep(delay * random.uniform(0.8, 1.3))
            is_first_request = False

            try:
                detail = self.parse_detail(url)
                enriched = {k: v for k, v in detail.items() if v}
                # 목록에서 뽑은 레퍼런스가 우선. 상세 JSON-LD의 sku는 사이트 내부 ID라
                # 목록의 스타일코드와 다를 수 있다 (Bottega: data-pid 766014VCPP11139 vs sku 813122207)
                if product.get("reference"):
                    enriched.pop("reference", None)
                if enriched:
                    product.update(enriched)
                    product["_detail_status"] = "complete"
                    product["_detail_done"] = True
                    product.pop("_detail_error", None)
                else:
                    fail_count += 1
                    product["_detail_status"] = "failed"
                    product["_detail_error"] = "empty_detail_result"
                    product.pop("_detail_done", None)

                if i < self._DETAIL_DIAG_LIMIT:
                    self._write_diag(i, url, detail)

                if download_images:
                    image_urls = [u.strip() for u in product.get("image_urls", "").split(",") if u.strip()]
                    if image_urls:
                        from utils.image_downloader import download_product_images, get_image_output_dir
                        ref = product.get("reference") or f"product_{i}"
                        dest = get_image_output_dir(brand_id, ref)
                        process_images = scraping_settings.get("process_images", False)
                        download_dest = dest / "original"
                        local_paths = download_product_images(image_urls, download_dest, self.driver)
                        if local_paths:
                            product["image_local_paths"] = ", ".join(local_paths)
                        if process_images and local_paths:
                            from utils.image_processor import process_downloaded_images
                            processed = process_downloaded_images(local_paths)
                            if processed:
                                product["image_processed_paths"] = ", ".join(processed)
            except SiteAccessDenied as exc:
                product["_detail_status"] = "failed"
                product["_detail_error"] = str(exc)
                product.pop("_detail_done", None)
                if on_checkpoint:
                    on_checkpoint(products)
                raise
            except Exception as exc:
                fail_count += 1
                product["_detail_status"] = "failed"
                product["_detail_error"] = str(exc)
                product.pop("_detail_done", None)
                try:
                    import traceback
                    project_root = Path(self.config.get("project_root", "."))
                    err_log = project_root / "tmp_debug" / "detail_errors.log"
                    err_log.parent.mkdir(parents=True, exist_ok=True)
                    with open(err_log, "a", encoding="utf-8") as f:
                        f.write(f"\n=== item {i} | {url} ===\n")
                        f.write(traceback.format_exc())
                except Exception:
                    pass

            # 체크포인트: N개마다 중간 저장 (저장 실패해도 크롤링은 계속)
            if on_checkpoint and (i + 1) % checkpoint_interval == 0:
                on_checkpoint(products)

        return products, fail_count

    _DETAIL_DIAG_LIMIT: int = 3

    def _write_diag(self, idx: int, url: str, detail: dict) -> None:
        project_root = Path(self.config.get("project_root", "."))
        brand_id = self.config.get("brand", {}).get("id", "unknown")
        diag_dir = project_root / "tmp_debug" / brand_id
        diag_dir.mkdir(parents=True, exist_ok=True)
        diag_path = diag_dir / f"diag_{idx + 1:02d}.json"
        diag_path.write_text(
            json.dumps({"url": url, "detail": detail}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def parse_detail(self, url: str) -> dict:
        if not self.driver:
            return {}

        self.driver.get(url)
        try:
            WebDriverWait(self.driver, 15).until(
                EC.presence_of_element_located((By.TAG_NAME, "body"))
            )
            lo, hi = self._detail_wait_range()
            time.sleep(random.uniform(lo, hi))
            self._wait_for_detail_content()
        except Exception:
            return {}

        html = self.driver.page_source
        block_reason = self._detect_block_reason(html)
        if block_reason:
            label = url.rstrip("/").split("/")[-1][:40]
            self._save_snapshot(f"detail_{label}", html, f"detail_{block_reason}")
            if self.stop_on_detail_access_denied:
                raise SiteAccessDenied(f"사이트가 상품 상세 접근을 제한했습니다 ({block_reason}).")
            return {}

        result = self._parse_detail_from_next_data(html)

        has_next_data = "<script id=\"__NEXT_DATA__\"" in html

        if not result.get("image_urls"):
            result["image_urls"] = self._extract_page_images(html)

        if not all(result.get(field) for field in ("description", "sizes", "colors", "material")):
            self._fill_from_selectors(html, result)

        if not any(v for v in result.values() if v):
            label = url.rstrip("/").split("/")[-1][:40]
            self._save_snapshot(f"detail_{label}", html, "detail_empty")

        return result

    def _detail_wait_range(self) -> tuple[float, float]:
        """상세 페이지 로딩 대기 범위 (초). 브랜드별로 오버라이드 가능."""
        return (2.0, 3.0)

    def _wait_for_detail_content(self) -> None:
        """Hook: 상세 페이지 주요 컨텐츠 렌더링 대기. 필요 시 브랜드별로 오버라이드."""
        pass

    def _parse_detail_from_next_data(self, html: str) -> dict:
        """__NEXT_DATA__에서 상세 정보를 추출합니다. 브랜드별로 오버라이드합니다."""
        soup = BeautifulSoup(html, "html.parser")
        script = soup.find("script", id="__NEXT_DATA__")
        if not script:
            return self._parse_detail_from_json_ld(html)

        try:
            data = json.loads(script.string)
            page_props = (data.get("props") or {}).get("pageProps") or {}
        except (json.JSONDecodeError, AttributeError):
            return {}

        product = self._find_detail_product(page_props)
        if not product:
            return {}

        return {
            "description": self._extract_description(product),
            "sizes": self._extract_sizes(product),
            "colors": self._join_values(
                product.get("color") or product.get("colors")
            ),
            "material": self._extract_material(product),
            "reference": self._join_values(
                product.get("sku")
                or product.get("mpn")
                or product.get("productID")
                or product.get("code")
            ),
            "image_urls": self._extract_image_urls(product),
        }

    def _parse_detail_from_json_ld(self, html: str) -> dict:
        """schema.org Product에서 상세 정보를 추출합니다.
        __NEXT_DATA__가 없는 사이트의 기본 경로 — 대부분의 브랜드가 이 경로로 처리됩니다."""
        soup = BeautifulSoup(html, "html.parser")

        for script in soup.select('script[type="application/ld+json"]'):
            try:
                payload = json.loads(script.string or script.get_text())
            except (json.JSONDecodeError, TypeError):
                continue

            for product in self._find_product_entries(payload):
                images = list(dict.fromkeys(self._collect_json_ld_images(product)))
                result = {
                    "description": self._html_to_lines(self._extract_description(product)),
                    "colors": self._join_values(product.get("color")),
                    "material": self._join_values(product.get("material")),
                    "sizes": self._join_values(product.get("size")),
                    "reference": self._join_values(product.get("sku") or product.get("mpn")),
                    "image_urls": ", ".join(images[:10]),
                }
                result = {k: v for k, v in result.items() if v}
                if result:
                    return result

        return {}

    @staticmethod
    def _html_to_lines(raw: str) -> str:
        """JSON-LD description은 <br>·<p>가 섞인 HTML인 경우가 많다. 엑셀 셀용 줄바꿈으로 바꾼다."""
        if not raw or "<" not in raw:
            return raw
        text = re.sub(r"<\s*(br|/p|/li|/div)\s*/?\s*>", "\n", raw, flags=re.IGNORECASE)
        text = BeautifulSoup(text, "html.parser").get_text()
        return "\n".join(line.strip() for line in text.splitlines() if line.strip())

    @staticmethod
    def _join_values(value) -> str:
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, list):
            values = []
            for item in value:
                if isinstance(item, dict):
                    item = (
                        item.get("name")
                        or item.get("value")
                        or item.get("label")
                        or item.get("text")
                        or ""
                    )
                text = str(item or "").strip()
                if text:
                    values.append(text)
            return ", ".join(dict.fromkeys(values))
        if isinstance(value, dict):
            return str(value.get("name") or value.get("value") or "").strip()
        return ""

    def _fill_from_selectors(self, html: str, result: dict) -> None:
        """앞 단계에서 못 찾은 필드를 CSS 셀렉터로 보완합니다."""
        detail_selectors = self.config.get("detail_selectors", {})
        soup = BeautifulSoup(html, "html.parser")

        for field in ("description", "colors", "material"):
            if result.get(field):
                continue
            selector = detail_selectors.get(field, "")
            if not selector:
                continue
            tags = soup.select(selector)
            texts = [t.get_text(separator=" ", strip=True) for t in tags]
            texts = [t for t in texts if t]
            if texts:
                result[field] = "\n".join(dict.fromkeys(texts))

        if not result.get("sizes"):
            selector = detail_selectors.get("sizes", "")
            if selector:
                tags = soup.select(selector)
                sizes = [t.get_text(strip=True) for t in tags if t.get_text(strip=True)]
                result["sizes"] = ", ".join(dict.fromkeys(sizes))

        if not result.get("image_urls"):
            selector = detail_selectors.get("images", "")
            if selector:
                imgs = soup.select(selector)
                urls = []
                for img in imgs:
                    candidates = [
                        img.get("data-src"),
                        img.get("data-lazy-src"),
                        img.get("src"),
                    ]
                    for srcset_attr in ("data-srcset", "srcset"):
                        srcset = str(img.get(srcset_attr) or "")
                        candidates.extend(
                            part.strip().split()[0]
                            for part in srcset.split(",")
                            if part.strip()
                        )
                    selected = next(
                        (
                            str(candidate).strip()
                            for candidate in candidates
                            if str(candidate or "").strip().startswith(("http://", "https://"))
                        ),
                        "",
                    )
                    if selected:
                        urls.append(selected)
                result["image_urls"] = ", ".join(dict.fromkeys(urls))

    # ── 상세 추출 공통 헬퍼 ───────────────────────────────────────────────────

    def _find_detail_product(self, page_props: dict) -> dict:
        """__NEXT_DATA__.props.pageProps 안에서 상품 상세 객체를 탐색합니다."""
        CANDIDATE_KEYS = ("product", "productDetails", "pdpData", "initialData", "productData")
        INDICATOR_KEYS = {"name", "title", "description", "images", "variants", "media"}

        for key in CANDIDATE_KEYS:
            val = page_props.get(key)
            if not isinstance(val, dict):
                continue
            if INDICATOR_KEYS & val.keys():
                return val
            # 1단계 더 내려가기 (e.g. pdpData.product)
            for subkey in ("product", "productDetails", "productData"):
                sub = val.get(subkey)
                if isinstance(sub, dict) and INDICATOR_KEYS & sub.keys():
                    return sub

        return {}

    def _extract_description(self, product: dict) -> str:
        for key in ("description", "longDescription", "shortDescription", "content", "details"):
            val = product.get(key, "")
            if isinstance(val, str) and val.strip():
                return val.strip()
            if isinstance(val, dict):
                text = val.get("text") or val.get("value") or val.get("content") or ""
                if text:
                    return str(text).strip()
        return ""

    def _extract_sizes(self, product: dict) -> str:
        candidates = (
            product.get("variants")
            or product.get("sizes")
            or product.get("skus")
            or product.get("attributes", {}).get("sizes")
        )
        if not isinstance(candidates, list):
            return ""

        sizes = []
        for item in candidates:
            if isinstance(item, str):
                sizes.append(item)
            elif isinstance(item, dict):
                label = (
                    item.get("size") or item.get("sizeLabel") or item.get("label")
                    or item.get("value") or item.get("name")
                )
                if label:
                    sizes.append(str(label))

        return ", ".join(dict.fromkeys(sizes))  # 순서 유지 중복 제거

    def _extract_material(self, product: dict) -> str:
        for key in ("material", "materials", "composition", "fabrication", "finishing"):
            val = product.get(key, "")
            if isinstance(val, str) and val.strip():
                return val.strip()
            if isinstance(val, dict):
                text = val.get("text") or val.get("value") or val.get("label") or ""
                if text:
                    return str(text).strip()
            if isinstance(val, list):
                text = self._join_values(val)
                if text:
                    return text
        for container_key in ("characteristics", "attributes"):
            container = product.get(container_key, {})
            if isinstance(container, dict):
                for mat_key in ("material", "materials", "composition"):
                    val = container.get(mat_key, "")
                    if val and isinstance(val, str):
                        return val.strip()
        return ""

    def _extract_image_urls(self, product: dict) -> str:
        urls: list[str] = []

        for key in ("images", "media", "mediaItems", "gallery", "photos"):
            items = product.get(key)
            if not isinstance(items, list):
                continue
            for item in items:
                if isinstance(item, str) and item.startswith("http"):
                    urls.append(item)
                elif isinstance(item, dict):
                    url = (
                        item.get("src") or item.get("url") or item.get("href")
                        or item.get("originalSrc")
                        or (item.get("large") or {}).get("url")
                        or (item.get("medium") or {}).get("url")
                    )
                    if url and isinstance(url, str) and url.startswith("http"):
                        urls.append(url)

        return ", ".join(dict.fromkeys(urls[:10]))  # 최대 10장, 중복 제거

    def _extract_page_images(self, html: str) -> str:
        """og:image, twitter:image, JSON-LD image 등 여러 소스에서 이미지 URL을 수집합니다."""
        soup = BeautifulSoup(html, "html.parser")
        urls: list[str] = []

        for prop in ("og:image", "og:image:url", "og:image:secure_url"):
            for tag in soup.find_all("meta", property=prop):
                url = tag.get("content", "")
                if url and url.startswith("http"):
                    urls.append(url)

        for name in ("twitter:image", "twitter:image:src"):
            for tag in soup.find_all("meta", attrs={"name": name}):
                url = tag.get("content", "")
                if url and url.startswith("http"):
                    urls.append(url)

        for script in soup.select('script[type="application/ld+json"]'):
            try:
                data = json.loads(script.string or script.get_text())
                urls.extend(self._collect_json_ld_images(data))
            except Exception:
                pass

        return ", ".join(list(dict.fromkeys(u for u in urls if u))[:10])

    def _collect_json_ld_images(self, data, _depth: int = 0) -> list[str]:
        """JSON-LD에서 이미지 URL을 재귀 탐색합니다 (최대 3단계)."""
        if _depth > 3:
            return []
        urls: list[str] = []
        if isinstance(data, dict):
            for key in ("image", "thumbnail", "thumbnailUrl", "logo"):
                val = data.get(key)
                if isinstance(val, str) and val.startswith("http"):
                    urls.append(val)
                elif isinstance(val, list):
                    for item in val:
                        if isinstance(item, str) and item.startswith("http"):
                            urls.append(item)
                        elif isinstance(item, dict):
                            url = item.get("url") or item.get("contentUrl", "")
                            if url and isinstance(url, str) and url.startswith("http"):
                                urls.append(url)
            for val in data.values():
                if isinstance(val, (dict, list)):
                    urls.extend(self._collect_json_ld_images(val, _depth + 1))
        elif isinstance(data, list):
            for item in data:
                urls.extend(self._collect_json_ld_images(item, _depth + 1))
        return urls

    # ── 공통 추출 유틸리티 ────────────────────────────────────────────────────

    def _extract_products_from_json_ld(self, html: str, category_name: str) -> list[dict]:
        soup = BeautifulSoup(html, "html.parser")
        scripts = soup.select('script[type="application/ld+json"]')

        products = []
        for script in scripts:
            raw_text = script.string or script.get_text(strip=True)
            if not raw_text:
                continue
            try:
                payload = json.loads(raw_text)
            except json.JSONDecodeError:
                continue
            for product_data in self._find_product_entries(payload):
                normalized = self._normalize_product(product_data, category_name)
                if normalized:
                    products.append(normalized)

        return self._deduplicate_by_url(products)

    def _find_product_entries(self, payload) -> list[dict]:
        found = []
        if isinstance(payload, dict):
            if payload.get("@type") in {"Product", "IndividualProduct", "ProductGroup"}:
                found.append(payload)
            for value in payload.values():
                found.extend(self._find_product_entries(value))
        elif isinstance(payload, list):
            for item in payload:
                found.extend(self._find_product_entries(item))
        return found

    def _normalize_product(self, product_data: dict, category_name: str) -> Optional[dict]:
        name = str(product_data.get("name", "")).strip()
        if not name:
            return None

        offers = product_data.get("offers", {})
        if isinstance(offers, list):
            offers = offers[0] if offers else {}

        raw_price = offers.get("price") if isinstance(offers, dict) else None
        detail_url = product_data.get("url", "") or product_data.get("@id", "")
        if detail_url and not detail_url.startswith("http"):
            detail_url = urljoin(self.BASE_URL, detail_url)

        reference = (
            product_data.get("sku")
            or product_data.get("productID")
            or product_data.get("mpn")
            or ""
        )
        colors = product_data.get("color", "")
        if isinstance(colors, list):
            colors = ", ".join(str(c).strip() for c in colors if str(c).strip())

        return {
            "category": category_name,
            "name": name,
            "price": self._parse_price_value(raw_price),
            "url": detail_url,
            "reference": str(reference).strip(),
            "colors": str(colors).strip(),
        }

    def _deduplicate_by_url(self, products: list[dict]) -> list[dict]:
        seen_identities: set[tuple[str, str]] = set()
        result = []
        for product in products:
            url = str(product.get("url") or "").strip()
            reference = str(product.get("reference") or "").strip()
            identity = ("reference", reference) if reference else (("url", url) if url else None)
            if identity is not None:
                if identity in seen_identities:
                    continue
                seen_identities.add(identity)
            # Anonymous products cannot safely be considered duplicates.
            result.append(product)
        return result

    def _parse_price_value(self, raw_price) -> Optional[int]:
        return parse_price_value(raw_price)

    # ── 봇 차단 감지 / 스냅샷 ────────────────────────────────────────────────

    def _detect_block_reason(self, html: str) -> Optional[str]:
        html_lower = html.lower()

        # Chrome NTP 또는 브라우저 내부 페이지에 착지한 경우 (네비게이션 실패)
        if "<cr-iconset" in html or "chrome://new-tab-page" in html_lower:
            return "browser_ntp_page"

        if "403 forbidden" in html_lower or "error 403" in html_lower:
            return "http_403_forbidden"
        if "access denied" in html_lower:
            # LV는 "REF #", 일반 Akamai는 "Reference #" 형식을 사용
            if "ref #" in html_lower or "reference #" in html_lower or "akamai" in html_lower:
                return "akamai_access_denied"
            return "general_access_denied"
        if "g-recaptcha" in html_lower or "cf-turnstile" in html_lower or "hcaptcha" in html_lower:
            return "captcha_challenge"
        if 'id="challenge-form"' in html_lower or 'id="challenge-running"' in html_lower:
            return "cloudflare_challenge"
        if "just a moment" in html_lower and "cloudflare" in html_lower:
            return "cloudflare_wait"
        if "page unavailable" in html_lower and "reference id" in html_lower:
            return "akamai_unavailable"
        if "id=" in html_lower and "ip=" in html_lower and "date/time=" in html_lower:
            return "waf_incident_report"
        distil_markers = (
            "distil_r_captcha",
            "distil_ident_block",
            "distilnetworks",
            "cdn.distil",
        )
        if (
            any(marker in html_lower for marker in distil_markers)
            or "imperva" in html_lower
            or "datadome" in html_lower
        ):
            return "advanced_bot_shield"

        return None

    def _save_snapshot(self, category_name: str, html: str, reason: str) -> Path:
        project_root = Path(self.config.get("project_root", "."))
        brand_id = self.config.get("brand", {}).get("id", "unknown")
        return save_html_snapshot(project_root, brand_id, category_name, html, reason)

    def _check_html_or_raise(self, category_name: str, html: str, products: list) -> None:
        block_reason = self._detect_block_reason(html)
        if block_reason:
            snapshot_path = self._save_snapshot(category_name, html, block_reason)
            raise RuntimeError(f"차단 페이지가 감지되었습니다 ({block_reason}): {snapshot_path}")

        if not products:
            snapshot_path = self._save_snapshot(category_name, html, "no_products")
            raise RuntimeError(f"상품을 찾지 못했습니다. HTML 저장: {snapshot_path}")

    # ── 팝업 처리 ─────────────────────────────────────────────────────────────

    def _dismiss_known_popups(self, scraping_settings: dict) -> None:
        popup_selectors = scraping_settings.get("popup_selectors", [
            "#onetrust-accept-btn-handler",
            "button[aria-label='Close']",
            "button[aria-label='close']",
            "button[class*='close']",
            "button[class*='modal-close']",
        ])
        popup_xpaths = scraping_settings.get("popup_xpaths", [
            "//button[contains(., '동의')]",
            "//button[contains(., 'Accept All')]",
            "//button[contains(., 'Accept')]",
            "//button[contains(., '닫기')]",
        ])

        for selector in popup_selectors:
            try:
                for element in self.driver.find_elements(By.CSS_SELECTOR, selector):
                    if element.is_displayed():
                        element.click()
                        return
            except Exception:
                continue

        for xpath in popup_xpaths:
            try:
                for element in self.driver.find_elements(By.XPATH, xpath):
                    if element.is_displayed():
                        element.click()
                        return
            except Exception:
                continue
