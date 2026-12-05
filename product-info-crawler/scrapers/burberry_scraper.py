import time

from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from .base_scraper import BaseScraper


class BurberryScraper(BaseScraper):
    BASE_URL = "https://kr.burberry.com"

    # PLP는 가상 스크롤 — 화면 밖 행은 DOM에서 제거된다(항상 4행 16개만 유지).
    # 끝까지 내린 뒤 page_source 한 번만 파싱하는 base 플로우로는 마지막 16개만 잡히므로
    # 스크롤 한 스텝마다 수확한다. 스텝은 행 높이(약 1330px)보다 작아야 행을 건너뛰지 않는다.
    _SCROLL_STEP_PX = 800
    # 자동 로딩은 100개에서 멈추고, 그 뒤로는 "더 보기" 버튼을 눌러야 다음 배치가 붙는다
    _VIEW_MORE_SELECTOR = "[data-test='shelf-view-more-accent-button']"

    def parse_category(self, category_name: str, url: str) -> list[dict]:
        settings = self.config.get("scraping_settings", {})
        selectors = self.config["selectors"]
        pause = float(settings.get("scroll_pause_time", 1.5))
        max_loops = int(settings.get("max_scroll_loops", 400))
        max_stalls = int(settings.get("max_placeholder_retries", 4))
        max_products = int(settings.get("max_products_per_category", 0))

        self._before_navigate(settings)
        self.driver.get(url)

        try:
            WebDriverWait(self.driver, settings.get("initial_wait_sec", 20)).until(
                lambda d: d.find_elements(By.CSS_SELECTOR, selectors["product_card"])
            )
        except Exception:
            html = self.driver.page_source
            self._check_html_or_raise(category_name, html, [])
            return []

        self._dismiss_known_popups(settings)

        products: list[dict] = []
        seen_urls: set[str] = set()
        stalls = 0

        for _ in range(max_loops):
            html = self.driver.page_source
            block_reason = self._detect_block_reason(html)
            if block_reason:
                snapshot_path = self._save_snapshot(category_name, html, block_reason)
                raise RuntimeError(f"차단 페이지가 감지되었습니다 ({block_reason}): {snapshot_path}")

            harvested = 0
            for product in self.extract_products_from_html(html, category_name, url):
                if product["url"] and product["url"] not in seen_urls:
                    seen_urls.add(product["url"])
                    products.append(product)
                    harvested += 1

            if max_products and len(products) >= max_products:
                products = products[:max_products]
                break

            before_y = self._scroll_y()
            clicked = self._advance(pause)
            if harvested or clicked or self._scroll_y() != before_y:
                stalls = 0
                continue

            # 바닥에 닿았고 새 카드도 없음 — 다음 배치가 늦게 붙는 경우가 있어 몇 번 더 기다린다
            stalls += 1
            if stalls >= max_stalls:
                break
            time.sleep(pause * 2)
        else:
            self.last_scroll_note = (
                f"{max_loops}회 스크롤 후에도 목록 끝에 닿지 못했습니다. max_scroll_loops를 늘리세요."
            )

        if not products:
            html = self.driver.page_source
            snapshot_path = self._save_snapshot(category_name, html, "no_products")
            raise RuntimeError(f"상품을 찾지 못했습니다. HTML 저장: {snapshot_path}")

        return products

    def _advance(self, pause: float) -> bool:
        """'더 보기'가 보이면 클릭(True), 아니면 한 스텝 스크롤(False)."""
        for button in self.driver.find_elements(By.CSS_SELECTOR, self._VIEW_MORE_SELECTOR):
            if button.is_displayed():
                self.driver.execute_script("arguments[0].click();", button)
                time.sleep(pause * 2)
                return True

        self.driver.execute_script("window.scrollBy(0, arguments[0]);", self._SCROLL_STEP_PX)
        time.sleep(pause)
        return False

    def _scroll_y(self) -> float:
        return self.driver.execute_script("return window.scrollY;")
