from .base_scraper import BaseScraper


class FendiScraper(BaseScraper):
    BASE_URL = "https://www.fendi.com"

    def _parse_detail_from_json_ld(self, html: str) -> dict:
        detail = super()._parse_detail_from_json_ld(html)

        # JSON-LD color가 "[브라운]"처럼 대괄호에 싸여 있다
        colors = detail.get("colors", "")
        if colors.startswith("[") and colors.endswith("]"):
            detail["colors"] = colors[1:-1].strip()

        return detail
