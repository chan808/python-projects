from bs4 import BeautifulSoup

from .base_scraper import BaseScraper


class BerlutiScraper(BaseScraper):
    BASE_URL = "https://www.berluti.com"

    def _parse_detail_from_json_ld(self, html: str) -> dict:
        """PDP의 JSON-LD는 ProductGroup 하나에 색상×사이즈 변형을 수십 개 나열한다.
        ProductGroup은 description이 비어 있어 기본 구현이 첫 변형으로 넘어가는데,
        그 변형은 현재 페이지와 다른 색상이라 색상·사이즈가 틀리게 들어온다.
        변형 기반 필드는 버리고 detail_selectors가 DOM에서 채우게 한다.
        이미지도 현재 색상 갤러리에서 직접 모은다 (JSON-LD는 전 색상이 섞여 있다)."""
        soup = BeautifulSoup(html, "html.parser")
        urls = [img.get("src") or img.get("data-src", "") for img in soup.select(".main-image-block img")]
        urls = [url for url in dict.fromkeys(urls) if url.startswith("http")]

        return {"image_urls": ", ".join(urls[:10])} if urls else {}
