import unittest

from scrapers.berluti_scraper import BerlutiScraper

_CONFIG = {
    "scraping_settings": {},
    "selectors": {
        "product_card": ".product-grid .product-tile-container",
        "name": ".tile-name",
        "price": ".sales",
        "link": ".tile-name",
        "colors": ".swatch-link.active",
    },
    "reference": {"source": "attr", "attrs": ["data-pid"]},
    "detail_selectors": {
        "description": ".tab-panel-content",
        "material": ".js-product-short-description",
        "sizes": ".select-size option:not(:first-child)",
    },
}

_LISTING_HTML = """
<div class="product-grid row no-gutters mb-6 mb-lg-7">
  <div class="col-6">
    <div class="product-tile-container product" data-product-tile data-pid="S6610-010">
      <div class="product-tile">
        <a class="d-block keep-tabindex" href="/ko-kr/swedou-seunikeojeu/S6610-010.html"></a>
        <div class="tile-details">
          <a class="tile-name position-static m-0" href="/ko-kr/swedou-seunikeojeu/S6610-010.html">
            <span class="tile-name-inner">쉐도우 스니커즈</span>
          </a>
          <div class="tile-material-description">나일론</div>
          <div class="tile-price">
            <p class="price">
              <span><span class="sales"><span class="value" content="1900000.00"></span><span>₩ 1,900,000</span></span></span>
            </p>
          </div>
          <div class="swatch-wrapper"><div class="tile-swatches">
            <a class="swatch-link " href="/ko-kr/swedou-seunikeojeu/S6610-008.html">Cloud White</a>
            <a class="swatch-link active" href="/ko-kr/swedou-seunikeojeu/S6610-010.html">Midnight Blue</a>
            <a class="swatch-link " href="/ko-kr/swedou-seunikeojeu/S6610-011.html">Earth Brown</a>
          </div></div>
        </div>
      </div>
    </div>
  </div>
</div>
"""

# 검색창 드롭다운에도 동일한 카드가 렌더링된다 — .product-grid 밖이라 잡히면 안 된다
_SEARCH_SUGGESTION_HTML = """
<form class="form-search">
  <div class="search-suggestions-product-container"><div class="search-suggestions-product-content">
    <div class="p-0 search-suggestions-product-listing">
      <div class="product-tile-container product" data-pid="S6609-004">
        <a class="tile-name" href="/ko-kr/x/S6609-004.html">다른 신발</a>
        <span class="sales">₩ 2,000,000</span>
      </div>
    </div>
  </div></div>
</form>
"""

_IMG = "https://www.berluti.com/dw/image/v2/BBMR_PRD/on/demandware.static/-/Sites-masterCatalog_Berluti"

_DETAIL_HTML = f"""
<html><body>
  <script type="application/ld+json">
  [{{"@context":"https://schema.org","@type":"ProductGroup","name":"쉐도우 스니커즈",
     "@id":"S6610-ZE6","description":"","productGroupID":"S6610-ZE6",
     "variesBy":["https://schema.org/color","https://schema.org/size"]}},
   {{"@context":"https://schema.org","@type":"Product","name":"쉐도우 스니커즈","description":"",
     "sku":"317191","mpn":"317191","color":"Cloud White","size":"5",
     "image":["{_IMG}/wrong-colorway_01.jpg"]}},
   {{"@context":"https://schema.org","@type":"Product","name":"쉐도우 스니커즈","description":"",
     "sku":"317192","mpn":"317192","color":"Midnight Blue","size":"7",
     "image":["{_IMG}/wrong-colorway_02.jpg"]}}]
  </script>
  <div class="main-image-block">
    <img class="pdp-image" src="{_IMG}/S6610-010_01.jpg">
    <img class="pdp-image" src="{_IMG}/S6610-010_02.jpg">
  </div>
  <div class="product-details-tabs">
    <div class="tabs-content">
      <div class="tab-panel"><div class="tab-panel-content active">테크니컬 세부 정보 로우 컷 스니커즈 고무 아웃솔</div></div>
      <div class="tab-panel"><div class="tab-panel-content">소재 테크니컬 니트 스크리토 자수</div></div>
    </div>
  </div>
  <p class="js-product-short-description">나일론</p>
  <div class="size-attribute-wrapper">
    <select class="select-size">
      <option>선택 크기</option><option>5</option><option>5.5</option><option>6</option>
    </select>
  </div>
</body></html>
"""


class BerlutiScraperTest(unittest.TestCase):
    def _scraper(self) -> BerlutiScraper:
        return BerlutiScraper(None, _CONFIG)

    def test_extract_products_from_listing(self) -> None:
        products = self._scraper().extract_products_from_html(
            _LISTING_HTML, "Shoes(Man)", "https://www.berluti.com/ko-kr/syujeu/"
        )

        self.assertEqual(len(products), 1)
        self.assertEqual(products[0]["name"], "쉐도우 스니커즈")
        self.assertEqual(products[0]["reference"], "S6610-010")
        self.assertEqual(products[0]["url"], "https://www.berluti.com/ko-kr/swedou-seunikeojeu/S6610-010.html")

    def test_price_skips_decimal_content_attribute(self) -> None:
        # `.value`의 content="1900000.00"은 parse_price의 int()에서 ValueError가 난다.
        # `.sales`는 content가 없어 텍스트에서 숫자만 뽑는 경로를 탄다.
        products = self._scraper().extract_products_from_html(_LISTING_HTML, "Shoes(Man)", "https://x.com/c")

        self.assertEqual(products[0]["price"], 1900000)

    def test_color_uses_active_swatch(self) -> None:
        products = self._scraper().extract_products_from_html(_LISTING_HTML, "Shoes(Man)", "https://x.com/c")

        self.assertEqual(products[0]["colors"], "Midnight Blue")

    def test_search_suggestion_tiles_are_not_collected(self) -> None:
        products = self._scraper().extract_products_from_html(
            _SEARCH_SUGGESTION_HTML, "Shoes(Man)", "https://x.com/c"
        )

        self.assertEqual(products, [])

    def test_detail_ignores_json_ld_variants_and_uses_gallery(self) -> None:
        detail = self._scraper()._parse_detail_from_json_ld(_DETAIL_HTML)

        self.assertEqual(detail["image_urls"], f"{_IMG}/S6610-010_01.jpg, {_IMG}/S6610-010_02.jpg")
        for field in ("colors", "sizes", "reference"):
            self.assertNotIn(field, detail)  # 첫 변형(Cloud White / size 5)을 절대 쓰지 않는다

    def test_detail_selectors_fill_description_material_sizes(self) -> None:
        scraper = self._scraper()
        result = scraper._parse_detail_from_json_ld(_DETAIL_HTML)
        scraper._fill_from_selectors(_DETAIL_HTML, result)

        self.assertEqual(result["material"], "나일론")
        self.assertEqual(result["sizes"], "5, 5.5, 6")
        self.assertIn("로우 컷 스니커즈", result["description"])
        self.assertNotIn("colors", result)  # 목록의 활성 스와치 색상이 덮이면 안 된다


if __name__ == "__main__":
    unittest.main()
