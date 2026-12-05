import json
import re
import urllib.parse
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from utils.helper import parse_price

from .base_scraper import BaseScraper

CELINE_BASE_URL = "https://www.celine.com"


class CelineScraper(BaseScraper):
    # 상세 스펙 라인 중 소재가 아닌(치수/법적고지) 라인을 걸러내기 위한 접두사
    _SKIP_PREFIXES = ("레퍼런스", "안감", "제조", "수입", "판매", "원산지", "상품정보", "제조국", "제조연월")
    _CM_RE = re.compile(r"\bcm\b", re.I)

    def parse_category(self, category_name: str, url: str) -> list[dict]:
        self.driver.get(url)

        selectors = self.config["selectors"]
        scraping_settings = self.config.get("scraping_settings", {})
        try:
            WebDriverWait(self.driver, 10).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, selectors["product_card"]))
            )
        except Exception:
            html = self.driver.page_source
            self._check_html_or_raise(category_name, html, [])
            return []

        self._dismiss_known_popups(scraping_settings)
        self._scroll_for_lazy_content(scraping_settings)

        html = self.driver.page_source
        soup = BeautifulSoup(html, "html.parser")
        cards = soup.select(selectors["product_card"])

        self._check_html_or_raise(category_name, html, cards)

        products = []
        seen_urls: set[str] = set()

        for card in cards:
            name_tag = card.select_one(selectors["name"])
            name = name_tag.get_text(strip=True) if name_tag else ""
            if not name:
                continue

            price_tag = card.select_one(selectors["price"])
            price = parse_price(price_tag) if price_tag else None

            link_tag = card.select_one(selectors["link"])
            href = link_tag["href"] if link_tag and link_tag.has_attr("href") else ""
            detail_url = self._normalize_url(urljoin(CELINE_BASE_URL, href)) if href else ""

            if detail_url and detail_url in seen_urls:
                continue
            seen_urls.add(detail_url)

            reference = colors = ""
            slider = card.select_one("div.m-tile-slider")
            if slider:
                pid = slider.get("data-pid", "")
                if pid:
                    parts = pid.split(".")
                    reference = f"{parts[0]}.{parts[1]}" if len(parts) >= 2 else pid

                gtm_raw = slider.get("data-gtm-data")
                if gtm_raw:
                    try:
                        decoded = urllib.parse.unquote(gtm_raw)
                        gtm = json.loads(decoded)
                        colors = gtm.get("productColor", "")
                    except json.JSONDecodeError:
                        pass

            products.append({
                "category": category_name,
                "name": name,
                "price": price,
                "url": detail_url,
                "reference": reference,
                "colors": colors,
            })

        return products

    # ── 상세 페이지 ────────────────────────────────────────────────────────────
    # Celine은 __NEXT_DATA__가 없는 SFCC 사이트. 상세 스펙(치수/소재/설명)은 "세부 사항"
    # 아코디언(div.m-accordion__panel)에, 이미지는 JSON-LD Product.image에 있음.
    # 색상은 카테고리 단계 gtm(productColor)에서 이미 채워짐.

    @staticmethod
    def _normalize_url(url: str) -> str:
        """Celine 카드 href는 한글 원문 경로 — chromedriver.get()이 거부하므로 percent-encode."""
        parts = urlsplit(url)
        return urlunsplit((
            parts.scheme, parts.netloc,
            quote(parts.path, safe="/%"),
            quote(parts.query, safe="=&%"),
            parts.fragment,
        ))

    def _detail_wait_range(self) -> tuple[float, float]:
        return (1.5, 2.5)

    def _wait_for_detail_content(self) -> None:
        try:
            WebDriverWait(self.driver, 12).until(
                lambda d: (
                    d.find_elements(By.CSS_SELECTOR, "li.m-accordion__item")
                    or d.find_elements(By.CSS_SELECTOR, 'script[type="application/ld+json"]')
                )
            )
        except Exception:
            pass

    def _parse_detail_from_next_data(self, html: str) -> dict:
        soup = BeautifulSoup(html, "html.parser")
        result: dict = {}

        panel_text = self._extract_details_panel(soup)
        if panel_text:
            lines = [ln.strip() for ln in panel_text.split("\n") if ln.strip()]
            cut = next((i for i, ln in enumerate(lines) if ln.startswith("상품정보")), len(lines))
            lines = lines[:cut]

            sizes = [self._clean_size(ln) for ln in lines if self._CM_RE.search(ln)]
            if sizes:
                result["sizes"] = ", ".join(dict.fromkeys(sizes))

            material = self._first_material_line(lines)
            if material:
                result["material"] = material

            desc = "\n".join(lines)
            if desc:
                result["description"] = desc

        images = self._extract_celine_ld_images(soup)
        if images:
            result["image_urls"] = images

        return result

    @staticmethod
    def _extract_details_panel(soup) -> str:
        """'세부 사항' 아코디언 패널 텍스트를 반환. 헤더 매칭 실패 시 치수를 포함한 첫 패널로 폴백."""
        items = soup.select("li.m-accordion__item")
        target = None
        for item in items:
            head = item.select_one("button, h2, h3, .m-accordion__header")
            if head and "세부" in head.get_text():
                target = item
                break
        if target is None:
            for item in items:
                panel = item.select_one("div.m-accordion__panel")
                if panel and "CM" in panel.get_text().upper():
                    target = item
                    break
        if target is None:
            return ""
        panel = target.select_one("div.m-accordion__panel")
        return panel.get_text("\n", strip=True) if panel else ""

    @staticmethod
    def _clean_size(line: str) -> str:
        idx = line.upper().find("CM")
        return line[:idx + 2].strip() if idx != -1 else line.strip()

    def _first_material_line(self, lines: list[str]) -> str:
        for line in lines:
            if self._CM_RE.search(line) or line.startswith(self._SKIP_PREFIXES):
                continue
            return line
        return ""

    @staticmethod
    def _extract_celine_ld_images(soup) -> str:
        for script in soup.select('script[type="application/ld+json"]'):
            try:
                data = json.loads(script.string or "")
            except (json.JSONDecodeError, TypeError):
                continue
            nodes = data.get("@graph") if isinstance(data, dict) else data
            if nodes is None:
                nodes = [data]
            for node in (nodes if isinstance(nodes, list) else [nodes]):
                if not isinstance(node, dict) or "Product" not in str(node.get("@type", "")):
                    continue
                imgs = node.get("image")
                urls: list[str] = []
                if isinstance(imgs, list):
                    for im in imgs:
                        url = im.get("contentUrl") if isinstance(im, dict) else im
                        if isinstance(url, str) and url.startswith("http"):
                            urls.append(url)
                elif isinstance(imgs, str) and imgs.startswith("http"):
                    urls.append(imgs)
                if urls:
                    return ", ".join(dict.fromkeys(urls[:10]))
        return ""
