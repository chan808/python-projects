import json
import re
import time
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from utils.helper import parse_price

from .base_scraper import BaseScraper


class GucciScraper(BaseScraper):
    BASE_URL = "https://www.gucci.com"
    _PAGE_LOAD_ATTEMPTS = 2
    # 제품 URL: ".../lady-lunetta-...-p-A0034BFAGGX9651" → 레퍼런스는 "-p-" 뒤 코드
    _SKU_RE = re.compile(r"-p-([A-Za-z0-9]+)")
    # 메인 치수 라인 판별 (스트랩 드롭 등 부가 cm 라인과 구분하기 위해 가로/지름 등 접두 키워드 요구)
    _PRIMARY_DIM_RE = re.compile(r"(가로|지름|너비|길이)\s*\d")
    # media.gucci.com은 경로의 크기 토큰으로 해상도가 정해진다. JSON-LD 기본값은 490x490이라
    # 1000px 출력에 미달 — 지원되는 최대 프리셋인 1200x1200으로 올린다.
    _MEDIA_SIZE_RE = re.compile(r"(?<=_)\d+x\d+(?=/)")
    # 소재 칼럼에서 걸러낼 법적/제조 고지 라인 (슈즈 등에서 섞여 나옴)
    _MATERIAL_SKIP_PREFIXES = (
        "제조자", "제조국", "제조원", "수입자", "수입원", "판매원", "품질보증",
        "AS", "품번", "원산지", "상품문의", "고객", "클라이언트", "무게",
    )

    # ── 카테고리 목록 추출 ─────────────────────────────────────────────────────
    # Gucci PLP은 무한스크롤이 아니라 "?page=N" URL 페이지네이션(페이지당 36건).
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
                break  # 새 상품 없음 (마지막 페이지 반복 응답 포함) → 종료
            if max_products and len(all_products) >= max_products:
                all_products = all_products[:max_products]
                break
        else:
            # 마지막 페이지에 닿기 전에 상한에 걸림 — 조용히 잘리지 않도록 알린다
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
        separator = "&" if "?" in url else "?"
        return f"{url}{separator}page={page}"

    def extract_products_from_html(self, html: str, category_name: str, category_url: str) -> list[dict]:
        selectors = self.config["selectors"]
        soup = BeautifulSoup(html, "html.parser")
        cards = soup.select(selectors["product_card"])

        products = []
        for card in cards:
            link = card.select_one(selectors["link"])
            if not link or not link.get("href"):
                continue
            href = urljoin(self.BASE_URL, link["href"])

            name_tag = card.select_one(selectors["name"])
            name = name_tag.get_text(strip=True) if name_tag else ""
            if not name:
                continue

            match = self._SKU_RE.search(href)
            price_tag = card.select_one(selectors["price"])

            products.append({
                "category": category_name,
                "name": name,
                "price": parse_price(price_tag) if price_tag else None,
                "url": href,
                "reference": match.group(1) if match else "",
                "colors": "",
                "material": "",
            })

        return self._deduplicate_by_url(products)

    # ── 상세 페이지 ────────────────────────────────────────────────────────────
    # Gucci는 __NEXT_DATA__가 없음. 설명·이미지·sku는 JSON-LD Product,
    # 색상은 variation selector, 소재/치수는 제품 상세 정보(ul.product-details-list)에 있음.

    def _detail_wait_range(self) -> tuple[float, float]:
        return (1.5, 2.5)

    def _wait_for_detail_content(self) -> None:
        try:
            WebDriverWait(self.driver, 12).until(
                lambda d: (
                    d.find_elements(By.CSS_SELECTOR, "ul[class*='product-details-list']")
                    or d.find_elements(By.CSS_SELECTOR, 'script[type="application/ld+json"]')
                )
            )
        except Exception:
            pass

    def _parse_detail_from_next_data(self, html: str) -> dict:
        soup = BeautifulSoup(html, "html.parser")
        result: dict = {}

        product = self._find_gucci_ld_product(soup)
        if product:
            desc = product.get("description")
            if isinstance(desc, str) and desc.strip():
                result["description"] = desc.strip()
            images = self._extract_gucci_ld_images(product.get("image"))
            if images:
                result["image_urls"] = images

        color_el = soup.select_one("span[class*='current-variation-value']")
        if color_el and color_el.get_text(strip=True):
            result["colors"] = color_el.get_text(strip=True)

        features = [
            li.get_text(" ", strip=True)
            for li in soup.select("ul[class*='product-details-list'] li")
        ]
        features = [f for f in features if f]
        if features:
            dims = [f for f in features if self._PRIMARY_DIM_RE.search(f)]
            if dims:
                result["sizes"] = " / ".join(dict.fromkeys(dims))
            material = [
                f for f in features
                if f not in dims and not f.startswith(self._MATERIAL_SKIP_PREFIXES)
            ]
            if material:
                result["material"] = "\n".join(material)

        return result

    @staticmethod
    def _find_gucci_ld_product(soup) -> dict:
        for script in soup.select('script[type="application/ld+json"]'):
            try:
                data = json.loads(script.string or "")
            except (json.JSONDecodeError, TypeError):
                continue
            nodes = data.get("@graph") if isinstance(data, dict) else data
            if nodes is None:
                nodes = [data]
            for node in (nodes if isinstance(nodes, list) else [nodes]):
                if isinstance(node, dict) and "Product" in str(node.get("@type", "")):
                    return node
        return {}

    @classmethod
    def _extract_gucci_ld_images(cls, imgs) -> str:
        urls: list[str] = []
        if isinstance(imgs, list):
            for im in imgs:
                url = im if isinstance(im, str) else (im.get("contentUrl") or im.get("url") if isinstance(im, dict) else "")
                if isinstance(url, str) and url.startswith("http"):
                    urls.append(cls._upsize_media_url(url))
        elif isinstance(imgs, str) and imgs.startswith("http"):
            urls.append(cls._upsize_media_url(imgs))
        return ", ".join(dict.fromkeys(urls[:10]))

    @classmethod
    def _upsize_media_url(cls, url: str) -> str:
        return cls._MEDIA_SIZE_RE.sub("1200x1200", url) if "media.gucci.com" in url else url
