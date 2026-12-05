from .base_scraper import BaseScraper


class BalenciagaScraper(BaseScraper):
    BASE_URL = "https://www.balenciaga.com"

    def extract_products_from_html(self, html: str, category_name: str, category_url: str) -> list[dict]:
        products = super().extract_products_from_html(html, category_name, category_url)

        # 색상 스와치의 스크린리더 텍스트는 "{색상} {상품명}" 형태 — 뒤쪽 상품명을 떼어낸다
        for product in products:
            colors = product["colors"]
            name = product["name"]
            if colors.endswith(name):
                product["colors"] = colors[: -len(name)].strip()

        return products

    def _parse_detail_from_json_ld(self, html: str) -> dict:
        detail = super()._parse_detail_from_json_ld(html)

        # JSON-LD sku는 상품에 따라 숫자 변형 ID라, 목록에서 얻은 스타일 코드를 덮어쓴다
        detail.pop("reference", None)
        return detail
