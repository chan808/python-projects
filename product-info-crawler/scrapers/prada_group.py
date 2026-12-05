import json
import time

from bs4 import BeautifulSoup
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from .base_scraper import BaseScraper


class PradaGroupScraper(BaseScraper):
    """Prada / Miu Miu 공통 동작.

    두 사이트는 같은 AEM + Algolia 플랫폼 위에 있어 목록 페이지네이션 방식과 상세 JSON-LD
    구조가 동일하다. 다른 것은 카드·상세 마크업뿐이고 그쪽은 브랜드 config의 selectors가 흡수한다.
    """

    # PDP는 Vue SPA — JSON-LD가 클라이언트에서 주입되므로 초기 HTML에는 없다
    _LD_PRODUCT_JS = (
        "return Array.from(document.querySelectorAll('script[type=\"application/ld+json\"]'))"
        ".some(function (s) { return s.textContent.indexOf('\"Product\"') > -1; });"
    )
    _PAGE_LOAD_ATTEMPTS = 2

    # ── 카테고리 목록 추출 ─────────────────────────────────────────────────────
    # PLP은 무한스크롤이 아니라 "{카테고리}/page/N" 경로 페이지네이션(페이지당 24~28건).
    # base의 스크롤 방식은 첫 페이지만 잡으므로 페이지를 순회한다.

    def parse_category(self, category_name: str, url: str) -> list[dict]:
        settings = self.config.get("scraping_settings", {})
        selectors = self.config["selectors"]
        max_pages = int(settings.get("max_pages", 30))
        max_products = int(settings.get("max_products_per_category", 0))
        page_pause = float(settings.get("scroll_pause_time", 3.0))

        self._before_navigate(settings)
        all_products: list[dict] = []
        seen_urls: set[str] = set()

        for page in range(1, max_pages + 1):
            page_url = self._page_url(url, page)
            loaded = self._load_listing_page(
                category_name,
                page_url,
                selectors["product_card"],
                float(settings.get("initial_wait_sec", 20)),
                page_pause,
            )
            if not loaded:
                if all_products:
                    self.last_scroll_note = (
                        f"{page}페이지를 {self._PAGE_LOAD_ATTEMPTS}회 불러오지 못해 "
                        f"{page - 1}페이지까지만 수집했습니다. "
                        "네트워크와 사이트 상태를 확인한 뒤 다시 실행하세요."
                    )
                break

            if page == 1:
                self._dismiss_known_popups(settings)
            time.sleep(page_pause)

            html = self.driver.page_source
            self._raise_if_blocked(category_name, html)

            page_products = self.extract_products_from_html(html, category_name, page_url)
            new = [p for p in page_products if p.get("url") and p["url"] not in seen_urls]
            for product in new:
                seen_urls.add(product["url"])
            all_products.extend(new)

            if not new:
                break
            if max_products and len(all_products) >= max_products:
                all_products = all_products[:max_products]
                break
        else:
            self.last_scroll_note = f"{max_pages}페이지까지만 수집했습니다. max_pages를 늘리세요."

        if not all_products:
            html = self.driver.page_source
            snapshot_path = self._save_snapshot(category_name, html, "no_products")
            raise RuntimeError(f"상품을 찾지 못했습니다. HTML 저장: {snapshot_path}")

        return all_products

    def _load_listing_page(
        self,
        category_name: str,
        page_url: str,
        product_card_selector: str,
        timeout: float,
        retry_pause: float,
    ) -> bool:
        """Load one PLP page, retrying one transient navigation/render failure."""
        for attempt in range(1, self._PAGE_LOAD_ATTEMPTS + 1):
            try:
                self.driver.get(page_url)
                WebDriverWait(self.driver, timeout).until(
                    lambda d: d.find_elements(By.CSS_SELECTOR, product_card_selector)
                )
                return True
            except Exception:
                try:
                    html = self.driver.page_source
                except Exception:
                    html = ""
                if html:
                    self._raise_if_blocked(category_name, html)
                if attempt < self._PAGE_LOAD_ATTEMPTS and retry_pause > 0:
                    time.sleep(min(retry_pause, 2.0))
        return False

    def _raise_if_blocked(self, category_name: str, html: str) -> None:
        block_reason = self._detect_block_reason(html)
        if block_reason:
            snapshot_path = self._save_snapshot(category_name, html, block_reason)
            raise RuntimeError(f"차단 페이지가 감지되었습니다 ({block_reason}): {snapshot_path}")

    @staticmethod
    def _page_url(url: str, page: int) -> str:
        return url if page == 1 else f"{url.rstrip('/')}/page/{page}"

    # ── 상세 페이지 ────────────────────────────────────────────────────────────
    # __NEXT_DATA__는 없고 JSON-LD Product만 있다 (base가 자동 폴백).
    # 색상·소재·치수는 JSON-LD에 없어 config의 detail_selectors로 채운다.

    def _wait_for_detail_content(self) -> None:
        try:
            WebDriverWait(self.driver, 12).until(lambda d: d.execute_script(self._LD_PRODUCT_JS))
        except Exception:
            pass

    def _parse_detail_from_next_data(self, html: str) -> dict:
        result = super()._parse_detail_from_next_data(html)

        # Product 노드의 image는 대표 1장뿐 — 갤러리는 별도 ImageObject 노드에 흩어져 있다
        images = self._collect_image_objects(html)
        if images:
            result["image_urls"] = ", ".join(images[:10])

        return result

    @staticmethod
    def _collect_image_objects(html: str) -> list[str]:
        soup = BeautifulSoup(html, "html.parser")
        urls: list[str] = []

        for script in soup.select('script[type="application/ld+json"]'):
            try:
                data = json.loads(script.string or "")
            except (json.JSONDecodeError, TypeError):
                continue
            for node in (data if isinstance(data, list) else [data]):
                if isinstance(node, dict) and node.get("@type") == "ImageObject":
                    url = node.get("contentUrl", "")
                    if isinstance(url, str) and url.startswith("http"):
                        urls.append(url)

        return list(dict.fromkeys(urls))
