from .base_scraper import BaseScraper


class BottegaScraper(BaseScraper):
    BASE_URL = "https://www.bottegaveneta.com"

    def extract_products_from_html(self, html: str, category_name: str, category_url: str) -> list[dict]:
        products = super().extract_products_from_html(html, category_name, category_url)

        # 카드의 스크린리더 텍스트는 "{색상} {상품명}" 형태 — 뒤쪽 상품명을 떼어낸다
        for product in products:
            colors = product["colors"]
            name = product["name"]
            if colors.endswith(name):
                product["colors"] = colors[: -len(name)].strip()

        return products
