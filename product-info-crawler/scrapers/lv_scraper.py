import json
import random
import re
import time
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.common.exceptions import TimeoutException

from utils.helper import parse_price
from utils.lv_catalog import category_id, product_reference
from crawler_core.run_types import SiteAccessDenied

from .base_scraper import BaseScraper


class LvScraper(BaseScraper):
    BASE_URL = "https://kr.louisvuitton.com"
    stop_on_detail_access_denied = True

    def extract_products_from_html(self, html: str, category_name: str, category_url: str) -> list[dict]:
        # __NEXT_DATA__는 색상/소재까지 담고 있지만 SSR 초기 배치만 들어 있어 스크롤로
        # 추가된 상품이 빠진다. DOM 카드와 합쳐야 어느 쪽도 누락되지 않는다.
        soup = BeautifulSoup(html, "html.parser")
        for section in soup.select("header, nav, footer, aside, [class*='recommend' i], "
                                   "[data-testid*='recommend' i], [class*='cross-sell' i]"):
            if section.parent and not section.find_parent(class_="lv-product-card"):
                section.decompose()
        merged: dict[str, dict] = {}
        for source in (
            self._extract_products_from_next_data(soup, category_name, category_url),
            self._extract_products_from_selectors(soup, category_name, category_url),
        ):
            for product in source:
                key = product.get("url") or product.get("reference") or product.get("name")
                existing = merged.setdefault(key, product)
                if existing is not product:
                    for field, value in product.items():
                        if value and not existing.get(field):
                            existing[field] = value

        products = list(merged.values()) or self._extract_products_from_json_ld(str(soup), category_name)
        for product in products:
            if not product.get("reference"):
                product["reference"] = product_reference(product.get("url") or "")
        return self._deduplicate_by_url(products)

    def _extract_loaded_category(self, html, category_name, expected_url):
        actual_url = self.driver.current_url
        expected = category_id(expected_url)
        if not expected or category_id(actual_url) != expected:
            raise ValueError(f"{category_name}의 설정 주소와 열린 페이지의 카테고리가 다릅니다: {actual_url}")
        return self.extract_products_from_html(html, category_name, expected_url)

    # ── 페이지 로딩 대기 ───────────────────────────────────────────────────────

    def _wait_for_content(self, scraping_settings: dict) -> None:
        """LV는 Next.js SSR 앱이므로 __NEXT_DATA__ 스크립트 태그 출현을 기다립니다.
        <body> 태그는 Chrome NTP에도 존재해 의미없는 조건이기 때문에 이 오버라이드가 필요합니다."""
        timeout = float(scraping_settings.get("initial_wait_sec", 20))

        # 도메인 미스매치 조기 감지 (NTP 또는 에러 페이지로 착지했을 경우)
        time.sleep(1.0)
        current_url = self.driver.current_url or ""
        if not current_url.startswith("https://kr.louisvuitton.com"):
            time.sleep(3.0)  # 아직 네비게이션 진행 중일 수 있으므로 추가 대기

        # __NEXT_DATA__ 또는 상품 카드가 DOM에 나타날 때까지 대기
        def content_ready(driver):
            if driver.find_elements(By.CSS_SELECTOR, "script#__NEXT_DATA__, li.lv-product-card, div.lv-product-card"):
                return True
            reason = self._detect_block_reason(driver.page_source)
            if reason and reason != "browser_ntp_page":
                raise SiteAccessDenied(f"루이비통이 상품 목록 접근을 제한했습니다 ({reason}).")
            return False

        try:
            WebDriverWait(self.driver, timeout).until(content_ready)
        except TimeoutException:
            pass

        time.sleep(random.uniform(1.0, 2.0))

    # ── 상세 페이지 ────────────────────────────────────────────────────────────

    def _detail_wait_range(self) -> tuple[float, float]:
        # __NUXT__는 SSR 초기 페이로드에 포함돼 로드 직후 사용 가능 → 짧은 settle만 필요
        return (0.8, 1.5)

    def _wait_for_detail_content(self) -> None:
        # 색상/소재/설명이 담긴 window.__NUXT__.data 출현을 대기 (DOM 렌더보다 빠르고 안정적)
        try:
            WebDriverWait(self.driver, 12).until(
                lambda d: d.execute_script("return !!(window.__NUXT__ && window.__NUXT__.data)")
            )
        except Exception:
            pass

    def _parse_detail_from_next_data(self, html: str) -> dict:
        # LV는 window.__NUXT__(SSR 페이로드)에 색상·소재·설명·치수·이미지가 모두 구조화돼 있음.
        # 렌더된 DOM(접이식 아코디언)은 상품별로 features ul 유무가 달라 색상·소재가 누락되므로
        # JSON을 1차 소스로 사용하고, 실패 시에만 base가 _fill_from_selectors(DOM)로 폴백한다.
        try:
            raw = self.driver.execute_script("return JSON.stringify(window.__NUXT__ || null)")
        except Exception:
            return {}
        if not raw:
            return {}
        try:
            nuxt = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return {}

        expected_sku = (self.driver.current_url or "").rstrip("/").split("/")[-1]
        product = self._find_lv_product(nuxt, expected_sku)
        if not product:
            return {}

        result: dict = {}

        desc = product.get("disambiguatingDescription")
        if isinstance(desc, str) and desc.strip():
            result["description"] = desc.strip()

        color = product.get("color") or product.get("macroColor")
        if isinstance(color, str) and color.strip():
            result["colors"] = color.strip()

        material = self._html_to_lines(product.get("detailedDescription", ""))
        if material:
            result["material"] = material

        images = self._collect_asset_images(product.get("assets"))
        if images:
            result["image_urls"] = images

        return result

    @staticmethod
    def _find_lv_product(nuxt, expected_sku: str) -> dict:
        """__NUXT__ 트리에서 상품 상세 객체를 탐색. 추천상품 혼입 방지를 위해 sku 일치 우선."""
        candidates: list[dict] = []

        def walk(node, depth: int = 0) -> None:
            if depth > 10:
                return
            if isinstance(node, dict):
                if node.get("detailedDescription") is not None or node.get("disambiguatingDescription") is not None:
                    candidates.append(node)
                for value in node.values():
                    walk(value, depth + 1)
            elif isinstance(node, list):
                for value in node:
                    walk(value, depth + 1)

        walk(nuxt)
        if expected_sku:
            for cand in candidates:
                if str(cand.get("sku", "")).upper() == expected_sku.upper():
                    return cand
        return candidates[0] if candidates else {}

    @staticmethod
    def _html_to_lines(raw: str) -> str:
        """detailedDescription HTML(<ul><li> 또는 <BR>- 두 포맷)을 줄바꿈 텍스트로 변환."""
        if not raw or not isinstance(raw, str):
            return ""
        text = BeautifulSoup(re.sub(r"<[bB][rR]\s*/?>", "\n", raw), "html.parser").get_text("\n")
        lines = [ln.strip(" -").strip() for ln in text.split("\n")]
        return "\n".join(ln for ln in lines if ln)

    @staticmethod
    def _collect_asset_images(assets) -> str:
        if not isinstance(assets, list):
            return ""
        urls = []
        for asset in assets:
            if not isinstance(asset, dict) or asset.get("isVideo") or asset.get("type") == "video":
                continue
            url = asset.get("url")
            if isinstance(url, str) and url.startswith("http"):
                urls.append(url)
        return ", ".join(dict.fromkeys(urls[:10]))

    def _fill_from_selectors(self, html: str, result: dict) -> None:
        # 엑셀 '소재' 칸에 넣을 li 개수 (조절하려면 아래 숫자 변경)
        MATERIAL_LI_COUNT = 5

        soup = BeautifulSoup(html, "html.parser")

        # 설명: "1934년 처음 소개된..." 으로 시작하는 상품 설명 단락
        if not result.get("description"):
            desc_el = soup.select_one("p.lv-product__description")
            if desc_el:
                result["description"] = desc_el.get_text(strip=True)

        # 사이즈: "23.5 x 17.5 x 11.5 cm" 형태의 치수 (없는 상품은 skip)
        if not result.get("sizes"):
            dim_el = soup.select_one("div.lv-product-dimension")
            if dim_el:
                bdo_texts = [b.get_text(strip=True) for b in dim_el.find_all("bdo") if b.get_text(strip=True)]
                if bdo_texts:
                    result["sizes"] = " ".join(bdo_texts) + " cm"

        # 색상(엑셀): "소재" 변형 버튼 우선 → 없으면 상세 특징 ul 첫 3개 li
        for btn in soup.select("button.lv-product-variations__selector"):
            title_el = btn.select_one("span.lv-product-variation-selector__title")
            if title_el and title_el.get_text(strip=True) == "소재":
                value_el = btn.select_one("span.lv-product-variation-selector__value")
                if value_el:
                    result["colors"] = value_el.get_text(strip=True)
                break

        if not result.get("colors"):
            ul = soup.select_one("div.lv-product-detailed-features__description ul")
            if ul:
                items = [li.get_text(strip=True) for li in ul.find_all("li", recursive=False) if li.get_text(strip=True)]
                if items:
                    result["colors"] = "\n".join(items[:3])

        # 소재(엑셀): 치수 아래 ul > li 첫 MATERIAL_LI_COUNT개를 줄바꿈으로 연결
        if not result.get("material"):
            ul = soup.select_one("div.lv-product-detailed-features__description ul")
            if ul:
                items = [li.get_text(strip=True) for li in ul.find_all("li", recursive=False)]
                result["material"] = "\n".join(items[:MATERIAL_LI_COUNT])

        # 이미지: og:image 등 메타 태그 기반
        if not result.get("image_urls"):
            result["image_urls"] = self._extract_page_images(html)

    # ── 카테고리 목록 추출 ─────────────────────────────────────────────────────

    def _extract_products_from_next_data(self, soup, category_name: str, category_url: str) -> list[dict]:
        script = soup.find("script", id="__NEXT_DATA__")
        if not script:
            return []

        try:
            data = json.loads(script.string)
            page_props = data.get("props", {}).get("pageProps", {})

            items: list = []
            if "category" in page_props:
                items = page_props["category"].get("products", [])
            elif "products" in page_props:
                items = page_props["products"]
            elif "searchResult" in page_props:
                items = page_props["searchResult"].get("products", [])
            elif "plpData" in page_props:
                items = page_props["plpData"].get("products", [])

            if not items:
                apollo = data.get("props", {}).get("apolloState", {})
                root = apollo.get("ROOT_QUERY") or {}
                category_key = category_id(category_url)
                for key, section in root.items():
                    if not category_key or category_key not in key or not isinstance(section, dict):
                        continue
                    section = apollo.get(section["__ref"], {}) if "__ref" in section else section
                    for entry in section.get("products") or section.get("hits") or []:
                        if isinstance(entry, dict):
                            item = apollo.get(entry["__ref"]) if "__ref" in entry else entry
                            if isinstance(item, dict):
                                items.append(item)

            if not items:
                for query in page_props.get("queries", []):
                    if "hits" in query:
                        items.extend(query["hits"])
                    elif "products" in query:
                        items.extend(query["products"])
        except Exception:
            return []

        products = []
        for item in items:
            name = item.get("name") or item.get("title") or item.get("titleInt")
            if not name and "attributes" in item:
                name = item["attributes"].get("name")
            if not name:
                continue

            sku = (
                item.get("sku")
                or item.get("identifier")
                or item.get("style_color_ref")
                or item.get("styleColorRef")
            )
            if not sku and "attributes" in item:
                sku = item["attributes"].get("sku") or item["attributes"].get("identifier")

            price_data = item.get("price")
            if not price_data and "attributes" in item:
                price_data = item["attributes"].get("price")
            if isinstance(price_data, list) and price_data:
                price_data = price_data[0]
            if isinstance(price_data, dict):
                price_val = price_data.get("value") or price_data.get("amount") or price_data.get("price")
            else:
                price_val = price_data

            url_path = item.get("url") or item.get("slug")
            if not url_path and "attributes" in item:
                url_path = item["attributes"].get("url") or (item["attributes"].get("productLink") or {}).get("uri")
            full_url = urljoin(self.BASE_URL, url_path) if url_path else ""

            # LV: color → 색상, subtitle/variantName → 소재 (e.g. "Monogram Canvas")
            color_raw = item.get("color")
            if not color_raw and "attributes" in item:
                color_raw = item["attributes"].get("color")

            subtitle_raw = item.get("subtitle") or item.get("variantName")
            if not subtitle_raw and "attributes" in item:
                subtitle_raw = item["attributes"].get("subtitle") or item["attributes"].get("variantName")

            if isinstance(color_raw, list):
                colors = ", ".join(str(c) for c in color_raw)
            elif isinstance(color_raw, dict):
                colors = color_raw.get("label", "") or color_raw.get("name", "")
            else:
                colors = str(color_raw).strip() if color_raw else ""

            material = str(subtitle_raw).strip() if subtitle_raw else ""

            products.append({
                "category": category_name,
                "name": str(name).strip(),
                "price": self._parse_price_value(price_val),
                "url": full_url,
                "reference": str(sku).strip() if sku else "",
                "colors": colors,
                "material": material,
            })

        return products

    def _extract_products_from_selectors(self, soup, category_name: str, category_url: str) -> list[dict]:
        selectors = self.config["selectors"]
        product_card_selector = selectors.get("product_card", "")
        if not product_card_selector:
            return []

        cards = soup.select(product_card_selector)

        sku_pattern = re.compile(r"(?<![A-Za-z0-9])(?=[A-Z0-9]{0,5}[0-9])(?=[A-Z0-9]{0,5}[A-Z])[A-Z0-9]{6}(?![A-Za-z0-9])")
        products = []

        for card in cards:
            name_tag = card.select_one(selectors.get("name", ""))
            price_tag = card.select_one(selectors.get("price", ""))
            link_tag = card.select_one(selectors.get("link", ""))

            name = name_tag.get_text(strip=True) if name_tag else ""
            if not name:
                continue

            href = ""
            if link_tag and link_tag.has_attr("href"):
                href = urljoin(category_url, link_tag["href"])
                if href and not href.startswith("http"):
                    href = urljoin(self.BASE_URL, href)
            sku = str(card.get("data-sku") or "").strip() or product_reference(href)
            if not sku:
                sku = self._extract_sku_from_card(card, name_tag, link_tag, sku_pattern)

            products.append({
                "category": category_name,
                "name": name,
                "price": parse_price(price_tag) if price_tag else None,
                "url": href,
                "reference": sku,
                "colors": "",
                "material": "",
            })

        return products

    def _extract_sku_from_card(self, card, name_tag, link_tag, sku_pattern: re.Pattern) -> str:
        for attr in ["id", "data-sku", "data-id"]:
            match = sku_pattern.search(card.get(attr, ""))
            if match:
                return match.group()

        if name_tag:
            title_tag = name_tag if name_tag.name == "h2" else name_tag.find_parent("h2")
            if title_tag and title_tag.has_attr("id"):
                match = sku_pattern.search(title_tag["id"])
                if match:
                    return match.group()

        if link_tag:
            match = sku_pattern.search(link_tag.get("id", "")) or sku_pattern.search(link_tag.get("href", ""))
            if match:
                return match.group()

        img_tag = card.select_one("img")
        if img_tag:
            src = img_tag.get("src", "") or img_tag.get("data-src", "")
            match = sku_pattern.search(src)
            if match:
                return match.group()

        return ""
