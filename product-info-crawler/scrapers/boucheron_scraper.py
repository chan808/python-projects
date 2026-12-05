from bs4 import BeautifulSoup

from .base_scraper import BaseScraper


class BoucheronScraper(BaseScraper):
    BASE_URL = "https://www.boucheron.com"

    def _parse_detail_from_next_data(self, html: str) -> dict:
        result = super()._parse_detail_from_next_data(html)

        # PDP의 og:image와 갤러리 img는 속성값이 공백으로 시작한다(content=" https://…").
        # base의 startswith("http") 필터가 전부 걸러내 이미지가 0장이 되므로 여기서 strip한다.
        images = self._gallery_images(html)
        if images:
            result["image_urls"] = ", ".join(images[:10])

        return result

    def _gallery_images(self, html: str) -> list[str]:
        selector = self.config.get("detail_selectors", {}).get("images", "")
        if not selector:
            return []

        soup = BeautifulSoup(html, "html.parser")
        urls = [
            (img.get("src") or img.get("data-src", "")).strip()
            for img in soup.select(selector)
        ]
        return [url for url in dict.fromkeys(urls) if url.startswith("http")]
