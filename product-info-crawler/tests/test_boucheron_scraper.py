import json
import unittest
from pathlib import Path

from scrapers.boucheron_scraper import BoucheronScraper

_CONFIG = json.loads(
    (Path(__file__).resolve().parents[1] / "config" / "boucheron.json").read_text(encoding="utf-8")
)

# https://www.boucheron.com/ko/jewelry/jewelry-category/rings.html 의 첫 카드 (이미지 영역 축약)
_LISTING_HTML = """
<ul class="grid grid-cols-2 lg:grid-cols-4">
  <li class="product-item flex flex-col w-full relative" data-product-id="12541">
    <a class="product-item-info" href="https://www.boucheron.com/ko/quatre-classique-xs-ring-jrg03330.html"
       data-product-name="Quatre Classique Ring XS" data-product-sku="JRG03330"
       data-product-price="7370000" data-product-category="RING">
      <div class="images-wrapper product-item-photo">
        <img class="product-image-photo" src=" https://dam.boucheron.com/addon/synolia/JRG03330_1.jpg?width=890">
      </div>
      <div class="product-item-details flex flex-col grow px-4">
        <div class="product-item-name mb-1.5 font-medium text-sm lowercase">
          콰트로 클래식 xs 링                                </div>
        <div class="product-sku text-xs"><span>ref ◌ JRG03330</span></div>
        <span class="product-price font-secondary text-xs">
          <div class="price-box price-final_price" data-role="priceBox"><span class="normal-price">
            <span class="price-container price-final_price tax weee">
              <span data-price-amount="7370000" data-price-type="finalPrice" class="price-wrapper"><span class="price">₩7,370,000</span></span>
            </span>
          </span></div>
        </span>
      </div>
    </a>
  </li>
</ul>
"""

# 같은 상품의 PDP. JSON-LD가 전혀 없고, 이미지 속성값이 공백으로 시작한다.
_DETAIL_HTML = """
<html><head>
  <meta property="og:image" content=" https://dam.boucheron.com/addon/synolia/JRG03330_1.jpg?width=265&height=265">
</head><body>
  <div class="product-media">
    <div class="product-gallery-image"><img src=" https://dam.boucheron.com/addon/synolia/JRG03330_1.jpg?width=809" alt="콰트로 클래식 XS 링"></div>
    <div class="product-gallery-image"><img src=" https://dam.boucheron.com/addon/synolia/JRG03330_2.jpg?width=809" alt="콰트로 클래식 XS 링"></div>
  </div>
  <div class="product-add-form">
    <select name="super_attribute[190]" class="form-select super-attribute-select hidden">
      <option :value="5804"> 43          </option>
      <option :value="5805"> 44          </option>
      <option :value="5806"> 45          </option>
    </select>
  </div>
  <div class="product-section">
    <div class="card w-full md:py-4">
      <div class="product attribute description text-left">
        <div class="value md:flex-1 md:p-2">콰트로 클래식 XS 링은 부쉐론을 대표하는 아이코닉한 디자인이 지닌 강렬함을 담아냅니다.</div>
      </div>
      <div class="product attribute size text-left">
        <div class="type uppercase">부쉐론의 추천</div>
        <div class="value md:flex-1 md:p-2">꼭 맞는 착용감을 원하신다면 평소 착용하시는 사이즈를 선택하시는 것을 권장합니다.</div>
      </div>
      <div class="product attribute composition text-left">
        <div class="type uppercase">소재</div>
        <div class="value md:flex-1 md:p-2">18K 옐로우 골드, 화이트 골드 및 핑크 골드<br>브라운 PVD</div>
      </div>
      <div class="product attribute stone-description text-left">
        <div class="type uppercase">스톤</div>
        <div class="value md:flex-1 md:p-2">43개의 라운드 다이아몬드 0.13캐럿</div>
      </div>
      <div class="product attribute sku text-left">
        <div class="type uppercase">제품</div>
        <div class="value md:flex-1 md:p-2">JRG03330</div>
      </div>
    </div>
  </div>
</body></html>
"""


class BoucheronScraperTest(unittest.TestCase):
    def _scraper(self) -> BoucheronScraper:
        return BoucheronScraper(None, _CONFIG)

    def test_extract_products_from_listing(self) -> None:
        products = self._scraper().extract_products_from_html(
            _LISTING_HTML, "Ring", "https://www.boucheron.com/ko/jewelry/jewelry-category/rings.html"
        )

        self.assertEqual(len(products), 1)
        self.assertEqual(products[0]["name"], "콰트로 클래식 xs 링")
        self.assertEqual(products[0]["reference"], "JRG03330")
        self.assertEqual(products[0]["price"], 7370000)
        self.assertEqual(
            products[0]["url"], "https://www.boucheron.com/ko/quatre-classique-xs-ring-jrg03330.html"
        )

    def test_gallery_images_survive_leading_space(self) -> None:
        result = self._scraper()._parse_detail_from_next_data(_DETAIL_HTML)

        self.assertEqual(
            result["image_urls"].split(", "),
            [
                "https://dam.boucheron.com/addon/synolia/JRG03330_1.jpg?width=809",
                "https://dam.boucheron.com/addon/synolia/JRG03330_2.jpg?width=809",
            ],
        )

    def test_base_image_extraction_drops_everything_without_the_override(self) -> None:
        # 오버라이드가 필요한 근거: base 경로만 쓰면 선행 공백 때문에 0장이 된다
        self.assertEqual(self._scraper()._extract_page_images(_DETAIL_HTML), "")

    def test_detail_selectors_fill_material_sizes_description(self) -> None:
        result: dict = {}
        self._scraper()._fill_from_selectors(_DETAIL_HTML, result)

        self.assertEqual(result["material"], "18K 옐로우 골드, 화이트 골드 및 핑크 골드 브라운 PVD\n43개의 라운드 다이아몬드 0.13캐럿")
        self.assertEqual(result["sizes"], "43, 44, 45")  # 링 호수
        self.assertTrue(result["description"].startswith("콰트로 클래식 XS 링은"))
        self.assertNotIn("착용감", result["description"])  # .attribute.size는 사이즈 가이드 문구라 제외


if __name__ == "__main__":
    unittest.main()
