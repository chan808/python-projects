import unittest

from scrapers.fendi_scraper import FendiScraper

_CONFIG = {
    "scraping_settings": {},
    "selectors": {
        "product_card": ".product[data-pid]",
        "name": ".pdp-link .link",
        "price": ".price .value",
        "link": ".pdp-link .link",
    },
    "reference": {"source": "attr", "attrs": ["data-pid"]},
}

_PDP = "https://www.fendi.com/kr-ko/%EC%97%AC%EC%84%B1/%EA%B0%80%EB%B0%A9_1/x-8bh379b1k0f0vat"

_LISTING_HTML = f"""
<ul class="row list-unstyled c-search-results__product-grid product-grid js-search-results-product-grid">
  <li class="c-tiles col-6 col-lg-3 d-flex flex-column">
    <div class="product " data-pid="8BH379B1K0F0VAT" data-product-name="펜디 매직 쇼퍼 라지">
      <div class="c-tiles__tile product-tile js-product-tile product-line-item d-flex flex-column">
        <div class="c-tiles__tile-body tile-body d-flex">
          <a class="link-background" href="{_PDP}" aria-label="펜디 매직 쇼퍼 라지"></a>
          <div class="flex-grow-1 px-0 d-flex flex-column align-items-center">
            <div class="pdp-link">
              <a class="link" href="{_PDP}">펜디 매직 쇼퍼 라지</a>
            </div>
            <div class="pricing-label-container flex-grow-1">
              <div class="price">
                <span><span class="sales"><span class="value" content="4430000"> ₩ 4,430,000 </span></span></span>
              </div>
            </div>
            <div class="color-swatches">
              <div class="swatches">
                <button class="swatch-button active" aria-label="펜디 매직 쇼퍼 라지 브라운">
                  <span class="swatch-square color-value swatch-mark active" data-color="브라운"></span>
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </li>
</ul>
"""

_DETAIL_HTML = """
<html><body><script type="application/ld+json">
{"@context":"https://schema.org","@type":"Product",
 "name":"펜디 매직 쇼퍼 라지 브라운 FF 자수 패브릭 쇼퍼",
 "sku":"8BH379B1K0F0VAT","mpn":"8BH379B1K0F0VAT",
 "color":"[브라운]","material":"70% 코튼",
 "description":"라지 펜디 매직 쇼퍼 백. 토바코 브라운 컬러 FF 모티프 자수의 패브릭 소재.",
 "image":["https://static.fendi.com/dam/is/image/fendi/8BH379B1K0F0VAT_01",
          "https://static.fendi.com/dam/is/image/fendi/8BH379B1K0F0VAT_02"],
 "offers":{"@type":"Offer","price":"4430000","priceCurrency":"KRW"}}
</script></body></html>
"""


class FendiScraperTest(unittest.TestCase):
    def _scraper(self) -> FendiScraper:
        return FendiScraper(None, _CONFIG)

    def test_extract_products_from_listing(self) -> None:
        products = self._scraper().extract_products_from_html(
            _LISTING_HTML, "Bag(Woman)", "https://www.fendi.com/kr-ko/여성/가방_1/토트백"
        )

        self.assertEqual(len(products), 1)
        self.assertEqual(products[0]["name"], "펜디 매직 쇼퍼 라지")
        self.assertEqual(products[0]["reference"], "8BH379B1K0F0VAT")
        self.assertEqual(products[0]["url"], _PDP)

    def test_price_uses_content_attribute(self) -> None:
        products = self._scraper().extract_products_from_html(_LISTING_HTML, "Bag(Woman)", "https://x.com/c")

        self.assertEqual(products[0]["price"], 4430000)

    def test_detail_from_json_ld_strips_bracketed_color(self) -> None:
        detail = self._scraper()._parse_detail_from_json_ld(_DETAIL_HTML)

        self.assertEqual(detail["colors"], "브라운")
        self.assertEqual(detail["material"], "70% 코튼")
        self.assertIn("펜디 매직 쇼퍼", detail["description"])
        self.assertEqual(
            detail["image_urls"],
            "https://static.fendi.com/dam/is/image/fendi/8BH379B1K0F0VAT_01, "
            "https://static.fendi.com/dam/is/image/fendi/8BH379B1K0F0VAT_02",
        )

    def test_detail_sku_matches_listing_reference(self) -> None:
        detail = self._scraper()._parse_detail_from_json_ld(_DETAIL_HTML)
        products = self._scraper().extract_products_from_html(_LISTING_HTML, "Bag(Woman)", "https://x.com/c")

        self.assertEqual(detail["reference"], products[0]["reference"])


if __name__ == "__main__":
    unittest.main()
