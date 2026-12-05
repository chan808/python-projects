import json
import unittest

from scrapers.ysl_scraper import YslScraper

_CONFIG = {
    "scraping_settings": {},
    "selectors": {
        "product_card": "li[id^='grid-item-']",
        "name": "h2[data-qa^='plp-product-title-']",
        "price": "span[data-qa^='plp-product-price-']",
        "link": "a[href*='/pr/']",
    },
    "reference": {"source": "regex", "target": "card", "pattern": "grid-item-([A-Z0-9]+)"},
}

_LISTING_HTML = """
<ul class="sc-ac0e3783-0 eRjrZr">
  <li id="grid-item-851432AAGWJ1000" class="sc-ac0e3783-2 IACkX">
    <article class="sc-28b876a5-0 dxShih">
      <a class="sc-dc47312-0 dIVpPk" href="https://www.ysl.com/ko-kr/pr/%25EA%25B0%2580%25EC%25A3%25BD-851432AAGWJ1000.html">
        <div class="sc-28b876a5-6 haFRaC">
          <img data-qa="plp-product-image-851432AAGWJ1000-0"
               src="https://saint-laurent.dam.kering.com/asset/11e7d554/Medium/851432AAGWJ1000_A.jpg?v=2"
               alt="가죽 소재 MOMBASA 스몰 백">
        </div>
        <div class="sc-28b876a5-8 jxFglk">
          <h2 data-qa="plp-product-title-851432AAGWJ1000" class="sc-28b876a5-17 caEKKe">가죽 소재 MOMBASA 스몰 백</h2>
          <div class="sc-28b876a5-19 iAiOBT">
            <div class="sc-e6c7a7f8-0 ePPbST">
              <p class="sc-e6c7a7f8-2 fObwHa">
                <span data-qa="plp-product-price-851432AAGWJ1000" class="sc-e6c7a7f8-3 cYwjuG">₩ 4,900,000</span>
              </p>
            </div>
          </div>
        </div>
      </a>
    </article>
  </li>
</ul>
"""


def _next_data_html(page_props: dict) -> str:
    payload = json.dumps({"props": {"pageProps": page_props}}, ensure_ascii=False)
    return f'<html><body><script id="__NEXT_DATA__" type="application/json">{payload}</script></body></html>'


_PAGE_PROPS = {
    "product": {
        "id": "851432AAGWJ1000",
        "name": "가죽 소재 MOMBASA 스몰 백",
        "macroColor": "블랙",
        "microColor": "블랙",
        "description": "MOMBASA 호보 백 스몰 버전을 현대적으로 재해석한 디자인입니다.",
        "compositionDetailsDisplay": "90% 카프스킨, 10% 브라스",
        "compliantComposition": "카프스킨,  브라스",
        "images": [
            {"src": "https://saint-laurent.dam.kering.com/asset/11e7d554/eCom/851432AAGWJ1000_A.jpg?v=2"},
            {"src": "https://saint-laurent.dam.kering.com/asset/f9459132/eCom/851432AAGWJ1000_Y.jpg?v=1"},
        ],
    },
    "variants": {
        "sizes": [{"value": "U", "displayValue": "U", "isSelected": True}],
    },
}


class YslScraperTest(unittest.TestCase):
    def _scraper(self) -> YslScraper:
        return YslScraper(None, _CONFIG)

    def test_extract_products_from_listing(self) -> None:
        products = self._scraper().extract_products_from_html(
            _LISTING_HTML, "Bag(Woman)", "https://www.ysl.com/ko-kr/ca/여성/핸드백"
        )

        self.assertEqual(len(products), 1)
        self.assertEqual(products[0]["name"], "가죽 소재 MOMBASA 스몰 백")
        self.assertEqual(products[0]["price"], 4900000)
        self.assertEqual(
            products[0]["url"],
            "https://www.ysl.com/ko-kr/pr/%25EA%25B0%2580%25EC%25A3%25BD-851432AAGWJ1000.html",
        )

    def test_reference_comes_from_grid_item_id(self) -> None:
        products = self._scraper().extract_products_from_html(_LISTING_HTML, "Bag(Woman)", "https://www.ysl.com/c")

        self.assertEqual(products[0]["reference"], "851432AAGWJ1000")

    def test_detail_from_next_data(self) -> None:
        detail = self._scraper()._parse_detail_from_next_data(_next_data_html(_PAGE_PROPS))

        self.assertEqual(detail["colors"], "블랙")
        self.assertEqual(detail["material"], "90% 카프스킨, 10% 브라스")
        self.assertEqual(detail["sizes"], "U")
        self.assertIn("MOMBASA", detail["description"])
        self.assertEqual(
            detail["image_urls"],
            "https://saint-laurent.dam.kering.com/asset/11e7d554/eCom/851432AAGWJ1000_A.jpg?v=2, "
            "https://saint-laurent.dam.kering.com/asset/f9459132/eCom/851432AAGWJ1000_Y.jpg?v=1",
        )

    def test_detail_falls_back_to_composition_when_display_missing(self) -> None:
        page_props = json.loads(json.dumps(_PAGE_PROPS))
        del page_props["product"]["compositionDetailsDisplay"]

        detail = self._scraper()._parse_detail_from_next_data(_next_data_html(page_props))

        self.assertEqual(detail["material"], "카프스킨,  브라스")

    def test_detail_falls_back_to_json_ld_without_next_data(self) -> None:
        html = """
        <html><body><script type="application/ld+json">
        [{"@type": "Product", "name": "가죽 소재 MOMBASA 스몰 백", "color": "블랙",
          "material": "카프스킨, 브라스", "sku": "",
          "description": "MOMBASA 호보 백.",
          "image": "https://saint-laurent.dam.kering.com/asset/11e7d554/eCom/851432AAGWJ1000_A.jpg"}]
        </script></body></html>
        """

        detail = self._scraper()._parse_detail_from_next_data(html)

        self.assertEqual(detail["colors"], "블랙")
        self.assertEqual(detail["material"], "카프스킨, 브라스")
        self.assertNotIn("reference", detail)  # sku가 빈 문자열이라 카드의 SKU를 덮어쓰지 않는다


if __name__ == "__main__":
    unittest.main()
