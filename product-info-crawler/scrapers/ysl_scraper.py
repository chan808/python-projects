import json

from bs4 import BeautifulSoup

from .base_scraper import BaseScraper


class YslScraper(BaseScraper):
    BASE_URL = "https://www.ysl.com"

    def _parse_detail_from_next_data(self, html: str) -> dict:
        """상세 정보가 pageProps.product와 pageProps.variants로 나뉘어 있어
        product 하위만 훑는 기본 구현으로는 색상·소재·사이즈를 찾지 못합니다."""
        soup = BeautifulSoup(html, "html.parser")
        script = soup.find("script", id="__NEXT_DATA__")
        if not script:
            return self._parse_detail_from_json_ld(html)

        try:
            page_props = json.loads(script.string)["props"]["pageProps"]
        except (json.JSONDecodeError, KeyError, TypeError, AttributeError):
            return {}

        product = page_props.get("product") or {}
        if not product:
            return {}

        sizes = (page_props.get("variants") or {}).get("sizes") or []

        return {
            "description": self._extract_description(product),
            "colors": product.get("microColor") or product.get("macroColor") or "",
            "material": (
                product.get("compositionDetailsDisplay")
                or product.get("compliantComposition")
                or ""
            ),
            "sizes": ", ".join(
                dict.fromkeys(
                    size["displayValue"] for size in sizes if size.get("displayValue")
                )
            ),
            "image_urls": self._extract_image_urls(product),
        }
