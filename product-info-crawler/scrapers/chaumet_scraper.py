from bs4 import BeautifulSoup

from .base_scraper import BaseScraper


class ChaumetScraper(BaseScraper):
    BASE_URL = "https://www.chaumet.com"

    def _parse_detail_from_next_data(self, html: str) -> dict:
        result = super()._parse_detail_from_next_data(html)

        # PDP에 JSON-LD Product가 없어 base는 og:image 1장만 채운다. 그러면 image_urls가
        # 비어 있지 않아 detail_selectors["images"] 폴백이 영영 실행되지 않는다.
        # 갤러리는 lazy 로딩이라 3번째부터 src가 없고 data-src에만 있다.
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
            img.get("data-src") or img.get("src", "")
            for img in soup.select(selector)
        ]
        return [url for url in dict.fromkeys(urls) if url.startswith("http")]
