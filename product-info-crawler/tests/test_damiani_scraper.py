import json
import unittest
from pathlib import Path

from scrapers.damiani_scraper import DamianiScraper

_CONFIG = json.loads(
    (Path(__file__).resolve().parents[1] / "config" / "damiani.json").read_text(encoding="utf-8")
)

# https://www.damiani.com/ko_kr/jewelry/rings 의 첫 카드 (srcset 축약)
_LISTING_HTML = """
<ol class="products list items product-items">
  <li class="item product product-item" data-index="1">
    <div class="product-item-info" id="product-item-info_128" data-container="product-grid">
      <a href="https://www.damiani.com/ko_kr/wrap-around-ring-in-white-gold-and-diamonds-20078477-c" class="product photo product-item-photo">
        <span class="product-image-container"><span class="product-image-wrapper">
          <img class="product-image-photo" alt="MIMOSA DAMIANI 20078477_c - 1"
               src="https://www.damiani.com/media/catalog/product/2/0/20078477_c_1.jpg?optimize=high&amp;fit=bounds&amp;height=606&amp;width=606">
        </span></span>
      </a>
      <div class="product details product-item-details">
        <h3 class="product-item-collection">mimosa</h3>
        <a class="product-item-link" href="https://www.damiani.com/ko_kr/wrap-around-ring-in-white-gold-and-diamonds-20078477-c">
          <h2 class="product-item-name">다이아몬드를 세팅한 화이트 골드 링</h2>
        </a>
        <div class="price-box price-final_price" data-role="priceBox" data-product-id="128">
          <span class="normal-price">
            <span class="price-container price-final_price tax weee">
              <span id="product-price-128" data-price-amount="11890000" data-price-type="finalPrice" class="price-wrapper"><span class="price">₩11,890,000</span></span>
            </span>
          </span>
        </div>
      </div>
    </div>
  </li>
</ol>
"""

# 네크리스 PDP. JSON-LD Product가 있고, 소재/스톤/캐럿/체인길이는 DOM 속성 테이블에 있다.
_DETAIL_HTML = """
<html><head>
  <script type="application/ld+json">
  {"@context":"https://schema.org","@type":"Product","name":"화이트 골드 다이아몬드 목걸이",
   "description":"Mimosa 컬렉션은 다미아노 그라시 다미아니가 모든 여성에게 바치는 경의의 표현이다.",
   "image":["https://www.damiani.com/media/catalog/product/2/0/20115857_1.jpg",
            "https://www.damiani.com/media/catalog/product/2/0/20115857_2.jpg"],
   "offers":{"@type":"Offer","price":47900000,"priceCurrency":"KRW"},
   "brand":{"@type":"Brand","name":"DAMIANI"},"sku":"20115857"}
  </script>
</head><body>
  <div class="product-details">
    <div class="product-detail-item justify-content-between align-items-center material">
      <span class="product-detail-label">소재</span><span class="product-detail-value">화이트 골드</span>
    </div>
    <div class="product-detail-item justify-content-between align-items-center stone_type">
      <span class="product-detail-label">스톤</span><span class="product-detail-value">다이아몬드</span>
    </div>
    <div class="product-detail-item justify-content-between align-items-center diamond_carats">
      <span class="product-detail-label">다이아몬드 캐럿을</span><span class="product-detail-value">10.23 Ct.</span>
    </div>
    <div class="product-detail-item justify-content-between align-items-center chain_lenght">
      <span class="product-detail-label">체인의 길이</span><span class="product-detail-value">42 cm</span>
    </div>
    <div class="product-detail-item justify-content-between align-items-center made_in_italy">
      <span class="product-detail-label">MADE IN ITALY</span><span class="product-detail-value"></span>
    </div>
  </div>
</body></html>
"""

# 링 PDP의 사이즈 셀렉트 — 첫 option은 값이 빈 플레이스홀더다
_RING_SIZE_HTML = """
<html><body>
  <select name="super_attribute[668]" id="attribute668" class="super-attribute-select">
    <option value="">옵션을 선택 하십시오...</option>
    <option value="344">10</option><option value="143">13</option><option value="161">16</option>
  </select>
</body></html>
"""


class DamianiScraperTest(unittest.TestCase):
    def _scraper(self) -> DamianiScraper:
        return DamianiScraper(None, _CONFIG)

    def test_extract_products_from_listing(self) -> None:
        products = self._scraper().extract_products_from_html(
            _LISTING_HTML, "Ring", "https://www.damiani.com/ko_kr/jewelry/rings"
        )

        self.assertEqual(len(products), 1)
        self.assertEqual(products[0]["name"], "다이아몬드를 세팅한 화이트 골드 링")
        # 카드에 SKU 속성이 없어 이미지 파일명에서 뽑는다 (URL 꼬리는 20078477-c 로 구분자가 다름)
        self.assertEqual(products[0]["reference"], "20078477_c")
        self.assertEqual(products[0]["price"], 11890000)

    def test_reference_regex_handles_sku_without_suffix(self) -> None:
        html = _LISTING_HTML.replace("20078477_c_1.jpg", "20115857_1.jpg")
        products = self._scraper().extract_products_from_html(html, "Ring", "https://www.damiani.com/x")

        self.assertEqual(products[0]["reference"], "20115857")

    def test_parse_detail_from_json_ld(self) -> None:
        result = self._scraper()._parse_detail_from_next_data(_DETAIL_HTML)

        self.assertEqual(result["reference"], "20115857")
        self.assertTrue(result["description"].startswith("Mimosa 컬렉션은"))
        self.assertEqual(
            result["image_urls"].split(", "),
            [
                "https://www.damiani.com/media/catalog/product/2/0/20115857_1.jpg",
                "https://www.damiani.com/media/catalog/product/2/0/20115857_2.jpg",
            ],
        )

    def test_detail_selectors_fill_material_and_chain_length(self) -> None:
        result: dict = {}
        self._scraper()._fill_from_selectors(_DETAIL_HTML, result)

        self.assertEqual(result["material"], "화이트 골드\n다이아몬드\n10.23 Ct.")
        self.assertEqual(result["sizes"], "42 cm")
        self.assertNotIn("MADE IN ITALY", result["material"])  # 값이 빈 항목은 자동 제외

    def test_ring_sizes_skip_placeholder_option(self) -> None:
        result: dict = {}
        self._scraper()._fill_from_selectors(_RING_SIZE_HTML, result)

        self.assertEqual(result["sizes"], "10, 13, 16")


if __name__ == "__main__":
    unittest.main()
