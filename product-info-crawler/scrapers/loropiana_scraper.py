from .base_scraper import BaseScraper


class LoropianaScraper(BaseScraper):
    """목록·상세 모두 config만으로 처리된다.
    registry가 브랜드마다 모듈을 요구해서 존재하는 파일."""

    BASE_URL = "https://kr.loropiana.com"
