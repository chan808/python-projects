import unittest
from unittest.mock import patch

from scrapers.celine_scraper import CelineScraper


class CelineScraperTest(unittest.TestCase):
    def _scraper(self) -> CelineScraper:
        return CelineScraper(None, {"scraping_settings": {}, "selectors": {}})

    def test_parse_detail_from_accordion_and_ld_images(self) -> None:
        html = """
        <html><head>
          <script type="application/ld+json">
          {"@context":"https://schema.org","@graph":[
            {"@type":"Product","name":"듀오 지퍼 백","sku":"L105T3N45.03MI",
             "image":[{"@type":"ImageObject","contentUrl":"https://image.celine.com/a.jpg"},
                      {"@type":"ImageObject","contentUrl":"https://image.celine.com/b.jpg"}]}
          ]}
          </script>
        </head><body>
          <ul>
            <li class="m-accordion__item">
              <button class="a-btn">세부 사항</button>
              <div class="m-accordion__panel">
                <p>36.5 x 24 x 10 CM (14.4 x 9.4 x 3.9 인치)</p>
                <p>트리옹프 캔버스, 내추럴 카프스킨 마감</p>
                <p>안감: 텍스타일</p>
                <p>레퍼런스: L105T3N45.03MI</p>
                <p>상품정보 제공고시</p>
                <p>제조원: 셀린느</p>
              </div>
            </li>
          </ul>
        </body></html>
        """
        result = self._scraper()._parse_detail_from_next_data(html)

        self.assertEqual(result["sizes"], "36.5 x 24 x 10 CM")
        self.assertEqual(result["material"], "트리옹프 캔버스, 내추럴 카프스킨 마감")
        self.assertIn("트리옹프 캔버스", result["description"])
        self.assertNotIn("상품정보", result["description"])  # 법적 고지는 잘라냄
        self.assertEqual(
            result["image_urls"],
            "https://image.celine.com/a.jpg, https://image.celine.com/b.jpg",
        )

    def test_normalize_url_percent_encodes_korean_path(self) -> None:
        raw = "https://www.celine.com/ko-kr/여성/핸드백/백-L105T3N45.03MI.html"
        encoded = CelineScraper._normalize_url(raw)
        self.assertNotIn("여성", encoded)
        self.assertTrue(encoded.startswith("https://www.celine.com/ko-kr/%"))
        self.assertTrue(encoded.endswith("-L105T3N45.03MI.html"))

    def test_listing_card_without_name_is_skipped(self) -> None:
        class Driver:
            page_source = '<article class="card"><a href="/product"></a></article>'

            def get(self, url):
                return None

        scraper = CelineScraper(
            Driver(),
            {
                "scraping_settings": {},
                "selectors": {
                    "product_card": ".card",
                    "name": ".missing-name",
                    "price": ".price",
                    "link": "a",
                },
            },
        )
        scraper._dismiss_known_popups = lambda settings: None
        scraper._scroll_for_lazy_content = lambda settings: None
        with patch("scrapers.celine_scraper.WebDriverWait") as wait:
            wait.return_value.until.return_value = True
            products = scraper.parse_category("Bags", "https://www.celine.com/bags")

        self.assertEqual(products, [])


if __name__ == "__main__":
    unittest.main()
