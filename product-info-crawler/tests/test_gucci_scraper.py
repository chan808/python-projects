import unittest

from scrapers.gucci_scraper import GucciScraper

_SELECTORS = {
    "product_card": "li[class*='grid_item_wrapper']",
    "name": "span.is-text-s-book",
    "price": "span[class*='details__price']",
    "link": "a[href*='-p-']",
}


class GucciScraperTest(unittest.TestCase):
    def _scraper(self) -> GucciScraper:
        return GucciScraper(None, {"scraping_settings": {}, "selectors": _SELECTORS})

    def test_extract_products_from_listing(self) -> None:
        html = """
        <ul>
          <li class="ProductGrid_grid_item_wrapper__8Dm5t">
            <a class="ProductGrid_product_card_link__vuwW_"
               href="/kr/ko/pr/women/handbags/lady-lunetta-chain-small-shoulder-bag-p-A0034BFAGGX9651">
              <span class="is-text-s-book">체인 스몰 숄더백</span>
              <span class="_product_card__product_info__details__price_hmysz_45">₩2,700,000</span>
            </a>
          </li>
        </ul>
        """
        products = self._scraper().extract_products_from_html(html, "Handbags(Woman)", "https://www.gucci.com/kr/ko/ca/women/handbags-c-women-handbags")

        self.assertEqual(len(products), 1)
        self.assertEqual(products[0]["name"], "체인 스몰 숄더백")
        self.assertEqual(products[0]["reference"], "A0034BFAGGX9651")
        self.assertEqual(products[0]["price"], 2700000)
        self.assertTrue(products[0]["url"].startswith("https://www.gucci.com/"))

    def test_parse_detail_extracts_color_material_size_images(self) -> None:
        html = """
        <html><head>
          <script type="application/ld+json">
          {"@context":"https://schema.org","@type":"Product","name":"체인 스몰 숄더백",
           "sku":"A0034BFAGGX9651","description":"구찌 프리마베라는 소재의 새로운 어휘를 확립합니다.",
           "image":["https://media.gucci.com/a.jpg","https://media.gucci.com/b.jpg"]}
          </script>
        </head><body>
          <span class="variations-container_variation-selector__current-variation-value__wYvdr">샌드/브라운 GG 캔버스</span>
          <ul class="product-details_product-details-list__2HUy4">
            <li>샌드/다크 브라운 GG 캔버스</li>
            <li>골드 톤 메탈 장식</li>
            <li>탈부착 가능한 체인 스트랩 드롭: 23cm</li>
            <li>가로 24.5cm x 세로 15cm x 깊이 5cm</li>
            <li>무게: 약 0.3kg</li>
          </ul>
        </body></html>
        """
        result = self._scraper()._parse_detail_from_next_data(html)

        self.assertEqual(result["colors"], "샌드/브라운 GG 캔버스")
        self.assertEqual(result["sizes"], "가로 24.5cm x 세로 15cm x 깊이 5cm")
        self.assertIn("샌드/다크 브라운 GG 캔버스", result["material"])
        self.assertIn("골드 톤 메탈 장식", result["material"])
        self.assertNotIn("무게", result["material"])
        self.assertNotIn("가로 24.5", result["material"])
        self.assertTrue(result["description"].startswith("구찌 프리마베라"))
        self.assertEqual(result["image_urls"], "https://media.gucci.com/a.jpg, https://media.gucci.com/b.jpg")

    def test_page_url(self) -> None:
        self.assertEqual(GucciScraper._page_url("https://x/ca/a-c-b", 2), "https://x/ca/a-c-b?page=2")
        self.assertEqual(GucciScraper._page_url("https://x/ca/a?q=1", 3), "https://x/ca/a?q=1&page=3")


if __name__ == "__main__":
    unittest.main()
