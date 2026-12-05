import time
from urllib.parse import quote, urlsplit, urlunsplit

from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from .base_scraper import BaseScraper


class BulgariScraper(BaseScraper):
    BASE_URL = "https://www.bulgari.com"

    # PLP는 24개씩 끊어 보여주고 "더 보기"를 눌러야 다음 24개가 붙는다.
    # 스크롤로는 안 늘고, ?limit=/?sz=/?page= 같은 페이지 크기 파라미터도 먹지 않는다.
    # 버튼 클래스가 emotion 해시(css-1wb8avr)라 텍스트로 찾는다.
    _MORE_BUTTON_XPATH = "//button[normalize-space()='더 보기']"

    def parse_category(self, category_name: str, url: str) -> list[dict]:
        settings = self.config.get("scraping_settings", {})
        selectors = self.config["selectors"]
        pause = float(settings.get("scroll_pause_time", 3.0))
        max_clicks = int(settings.get("max_scroll_loops", 40))
        max_products = int(settings.get("max_products_per_category", 0))

        self._before_navigate(settings)
        self.driver.get(url)

        try:
            WebDriverWait(self.driver, settings.get("initial_wait_sec", 30)).until(
                lambda d: d.find_elements(By.CSS_SELECTOR, selectors["product_card"])
            )
        except Exception:
            html = self.driver.page_source
            self._check_html_or_raise(category_name, html, [])
            return []

        self._dismiss_known_popups(settings)

        # 카드는 누적되므로(가상 스크롤 아님) 다 불러온 뒤 한 번만 파싱한다
        loaded = 0
        for _ in range(max_clicks):
            cards = self.driver.find_elements(By.CSS_SELECTOR, selectors["product_card"])
            if len(cards) == loaded:
                break  # 클릭했는데 늘지 않음 → 마지막 배치
            loaded = len(cards)
            if max_products and loaded >= max_products:
                break
            if not self._click_more(pause):
                break
        else:
            self.last_scroll_note = (
                f"'더 보기'를 {max_clicks}회 눌렀지만 끝에 닿지 못했습니다. max_scroll_loops를 늘리세요."
            )

        html = self.driver.page_source
        block_reason = self._detect_block_reason(html)
        if block_reason:
            snapshot_path = self._save_snapshot(category_name, html, block_reason)
            raise RuntimeError(f"차단 페이지가 감지되었습니다 ({block_reason}): {snapshot_path}")

        products = self.extract_products_from_html(html, category_name, url)
        if max_products and len(products) > max_products:
            products = products[:max_products]

        if not products:
            snapshot_path = self._save_snapshot(category_name, html, "no_products")
            raise RuntimeError(f"상품을 찾지 못했습니다. HTML 저장: {snapshot_path}")

        return products

    def extract_products_from_html(self, html: str, category_name: str, category_url: str) -> list[dict]:
        products = super().extract_products_from_html(html, category_name, category_url)

        # 슬러그형 href는 한글 원문 경로("/ko-kr/주얼리/네크리스/비제로원-...") — driver.get()이 거부한다
        for product in products:
            product["url"] = self._normalize_url(product["url"])

        return products

    @staticmethod
    def _normalize_url(url: str) -> str:
        parts = urlsplit(url)
        return urlunsplit((
            parts.scheme, parts.netloc,
            quote(parts.path, safe="/%"),
            parts.query, parts.fragment,
        ))

    def _click_more(self, pause: float) -> bool:
        for button in self.driver.find_elements(By.XPATH, self._MORE_BUTTON_XPATH):
            if button.is_displayed():
                self.driver.execute_script("arguments[0].click();", button)
                time.sleep(pause)
                return True
        return False
