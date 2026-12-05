import unittest

from scrapers.loropiana_scraper import LoropianaScraper

_CONFIG = {
    "scraping_settings": {},
    "selectors": {
        "product_card": ".algolia-grid .product[data-pid]",
        "name": ".pdp-link .link",
        "price": ".price",
        "link": "a[href]",
    },
    "reference": {"source": "attr", "attrs": ["data-pid"]},
    "detail_selectors": {"sizes": ".select-size option:not(:first-child)"},
}

_PATH = "/ko/%EC%97%AC%EC%84%B1/%EB%8B%88%ED%8A%B8%EC%9B%A8%EC%96%B4/x-FRW1410_42T2.html"

# 같은 상품이 보이는 Algolia 그리드와 숨김 SEO 그리드에 한 번씩, 총 두 번 렌더링된다
_LISTING_HTML = f"""
<div class="ais-InstantSearch-inner">
  <div class="kl-content-grab hide">
    <ol class="ais-InfiniteHits-list row product-grid">
      <li class="ais-InfiniteHits-item col-6 col-md-3">
        <div class="product" data-pid="FRW1410_42T2">
          <a href="https://kr.loropiana.com{_PATH}"></a>
          <div class="pdp-link"><p class="link small mb-1">크로커스 드레스</p></div>
          <div class="price">₩4,700,000</div>
        </div>
      </li>
    </ol>
  </div>
  <div class="algolia-grid js-algolia-grid kl_custom-style">
    <div class="ais-InfiniteHits col-12">
      <ol class="ais-InfiniteHits-list row product-grid">
        <li class="ais-InfiniteHits-item col-6 col-md-3">
          <div class="product" data-pid="FRW1410_42T2">
            <button class="add-to-wish-list btn-wishlist"></button>
            <a href="{_PATH}"></a>
            <div class="pdp-link">
              <p class="link small mb-1">크로커스 드레스</p>
              <p class="text-primary small">실크</p>
            </div>
            <div class="price">₩4,700,000</div>
          </div>
        </li>
        <li class="ais-InfiniteHits-item col-6 col-md-3">
          <div class="product" data-pid="FRW2889_W000">
            <a href="/ko/x-FRW2889_W000.html"></a>
            <div class="pdp-link"><p class="link small mb-1">패럴 케이프</p><p class="text-primary small">캐시미어</p></div>
            <div class="price">₩9,700,000</div>
          </div>
        </li>
      </ol>
    </div>
  </div>
</div>
"""

_DETAIL_HTML = """
<html><body>
  <script type="application/ld+json">
  {"@context":"https://schema.org","@type":"Product","name":"크로커스 드레스",
   "sku":"FRW1410_42T2_NR","color":"문릿 라일락","material":"실크",
   "description":"실크 소재의 크로커스 드레스.",
   "image":["https://kr.loropiana.com/img/FRW1410_42T2_1.jpg",
            "https://kr.loropiana.com/img/FRW1410_42T2_2.jpg"]}
  </script>
  <div class="attribute container__size">
    <select class="d-none custom-select form-control select-size">
      <option>선택 Size</option>
      <option>36</option><option>38</option><option>40</option><option>42</option>
    </select>
  </div>
</body></html>
"""


class LoropianaScraperTest(unittest.TestCase):
    def _scraper(self) -> LoropianaScraper:
        return LoropianaScraper(None, _CONFIG)

    def test_hidden_seo_grid_is_not_collected_twice(self) -> None:
        products = self._scraper().extract_products_from_html(
            _LISTING_HTML, "Outerwear(Woman)", "https://kr.loropiana.com/ko/c/여성/니트웨어"
        )

        self.assertEqual(len(products), 2)
        self.assertEqual([p["reference"] for p in products], ["FRW1410_42T2", "FRW2889_W000"])

    def test_name_excludes_material_subtitle(self) -> None:
        products = self._scraper().extract_products_from_html(_LISTING_HTML, "Outerwear(Woman)", "https://x.com/c")

        # .pdp-link 전체를 쓰면 "크로커스 드레스 실크"가 된다 — .link 만 이름이다
        self.assertEqual(products[0]["name"], "크로커스 드레스")
        self.assertEqual(products[0]["price"], 4700000)

    def test_relative_href_resolves_against_category_url(self) -> None:
        products = self._scraper().extract_products_from_html(
            _LISTING_HTML, "Outerwear(Woman)", "https://kr.loropiana.com/ko/c/여성/니트웨어"
        )

        self.assertEqual(products[0]["url"], f"https://kr.loropiana.com{_PATH}")

    def test_detail_from_json_ld(self) -> None:
        detail = self._scraper()._parse_detail_from_json_ld(_DETAIL_HTML)

        self.assertEqual(detail["colors"], "문릿 라일락")
        self.assertEqual(detail["material"], "실크")
        self.assertIn("크로커스", detail["description"])

    def test_sizes_come_from_select_without_placeholder(self) -> None:
        scraper = self._scraper()
        result = scraper._parse_detail_from_json_ld(_DETAIL_HTML)
        scraper._fill_from_selectors(_DETAIL_HTML, result)

        self.assertEqual(result["sizes"], "36, 38, 40, 42")

    def test_detail_sku_suffix_does_not_replace_listing_reference(self) -> None:
        detail = self._scraper()._parse_detail_from_json_ld(_DETAIL_HTML)
        products = self._scraper().extract_products_from_html(_LISTING_HTML, "Outerwear(Woman)", "https://x.com/c")

        # 상세 sku는 "_NR"이 붙어 목록 data-pid와 다르다. base가 목록 값을 우선한다.
        self.assertEqual(detail["reference"], "FRW1410_42T2_NR")
        self.assertEqual(products[0]["reference"], "FRW1410_42T2")


if __name__ == "__main__":
    unittest.main()
