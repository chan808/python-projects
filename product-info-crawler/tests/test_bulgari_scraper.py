import unittest

from scrapers.bulgari_scraper import BulgariScraper

_CONFIG = {
    "scraping_settings": {},
    "selectors": {
        "product_card": ".product-tile",
        "name": ".product-tile__title",
        "price": ".product-tile__price",
        "link": ".product-tile__anchor",
        "colors": ".product-tile__details > p:not(.product-tile__flag)",
    },
    "reference": {"source": "attr", "attrs": ["data-sku"]},
}

# 실제 PLP 마크업에서 이미지 갤러리만 걷어낸 것. emotion 해시 클래스(css-*)는 원본 그대로 둔다 —
# 골드 컬러 p에는 BEM 클래스가 없어서 flag 배지를 제외한 형제 p로 잡는 게 전제이기 때문.
_CARD = """
<div class="chakra-aspect-ratio product-tile css-1q6hdzx" data-product-id="357255" data-sku="357255" data-testid="product-tile">
 <div class="product-tile__wrapper css-1y4vlra" data-prefetch="productWithPrimaryCategory">
  <a class="chakra-link product-tile__anchor css-1i1yjzc" href="/ko-kr/주얼리/네크리스/비제로원-네크리스-로즈-골드-357255">
   <span class="css-idkz9h">비제로원 네크리스</span>
  </a>
  <div class="chakra-stack product-tile__details css-1u2wdeh">
   <p class="chakra-text product-tile__flag css-1ygxn5h">베스트 셀러</p>
   <p class="chakra-text css-16yz1ii">로즈 골드</p>
   <h2 class="chakra-heading product-tile__title css-14o9bre">비제로원 네크리스</h2>
   <div data-testid="display-price" class="css-0">
    <span class="chakra-text product-tile__price css-hyf554" data-testid="product-tile-price"
          aria-label="현재 가격 ₩3,550,000">₩3,550,000</span>
    <span class="css-idkz9h">현재 가격 ₩3,550,000</span>
   </div>
  </div>
 </div>
</div>
"""

# PDP JSON-LD는 color/material/sku를 다 준다. description은 상품명과 같은 값이고 size 키는 없다.
_DETAIL = """
<html><head>
<script type="application/ld+json">
{"@context":"http://schema.org/","@type":"Product","name":"비제로원 네크리스","description":"비제로원 네크리스",
 "sku":"357255","category":"네크리스","material":"Rose gold","color":"Rose gold",
 "brand":{"@type":"brand","name":"Bvlgari"},
 "image":["https://media.bulgari.com/image/upload/c_fill,h_490,w_490/q_auto/f_auto/1149983.png"],
 "offers":{"@type":"Offer","priceCurrency":"KRW","price":"3550000"}}
</script>
</head><body></body></html>
"""

_CATEGORY_URL = "https://www.bulgari.com/ko-kr/%EC%A3%BC%EC%96%BC%EB%A6%AC/%EB%A7%81"


class BulgariScraperTest(unittest.TestCase):
    def _scraper(self) -> BulgariScraper:
        return BulgariScraper(None, _CONFIG)

    def _parse(self, html: str) -> list[dict]:
        return self._scraper().extract_products_from_html(html, "Ring", _CATEGORY_URL)

    def test_extract_products_from_listing(self) -> None:
        products = self._parse(_CARD)

        self.assertEqual(len(products), 1)
        self.assertEqual(products[0]["name"], "비제로원 네크리스")
        self.assertEqual(products[0]["price"], 3550000)
        self.assertEqual(products[0]["reference"], "357255")
        self.assertEqual(products[0]["category"], "Ring")

    def test_gold_colour_is_taken_from_the_non_flag_paragraph(self) -> None:
        # 배지("베스트 셀러")가 아니라 골드 컬러가 잡혀야 한다
        self.assertEqual(self._parse(_CARD)[0]["colors"], "로즈 골드")

    def test_colour_still_found_when_badge_absent(self) -> None:
        html = _CARD.replace('<p class="chakra-text product-tile__flag css-1ygxn5h">베스트 셀러</p>', "")

        self.assertEqual(self._parse(html)[0]["colors"], "로즈 골드")

    def test_korean_slug_url_is_percent_encoded(self) -> None:
        url = self._parse(_CARD)[0]["url"]

        self.assertNotIn("주얼리", url)
        self.assertTrue(url.startswith("https://www.bulgari.com/ko-kr/%"))
        self.assertTrue(url.endswith("-357255"))

    def test_duplicate_cards_are_deduplicated_by_url(self) -> None:
        self.assertEqual(len(self._parse(_CARD + _CARD)), 1)

    def test_parse_detail_from_json_ld(self) -> None:
        result = self._scraper()._parse_detail_from_next_data(_DETAIL)

        self.assertEqual(result["colors"], "Rose gold")
        self.assertEqual(result["material"], "Rose gold")
        self.assertEqual(result["reference"], "357255")
        self.assertNotIn("sizes", result)  # JSON-LD에 size 없음 — 사이즈는 드로어라 수집 불가


if __name__ == "__main__":
    unittest.main()
