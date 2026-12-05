import json
import unittest
from pathlib import Path

from scrapers.chaumet_scraper import ChaumetScraper

_CONFIG = json.loads(
    (Path(__file__).resolve().parents[1] / "config" / "chaumet.json").read_text(encoding="utf-8")
)

# https://www.chaumet.com/kr_kr/jewellery/rings 의 첫 카드 (이미지 영역 축약)
_LISTING_HTML = """
<div class="c-product-card ">
  <div class="c-product-card__body u-overflow-hidden">
    <div class="c-product-card__top u-flex">
      <div class="card__top-left u-blue"></div>
      <div class="card__top-right u-blue">
        <a class="action towishlist add-to-wishlist u-block" href="#"
           data-product-name="비 드 쇼메(Bee de Chaumet) 링" data-product-sku="081933"></a>
      </div>
    </div>
    <a href="https://www.chaumet.com/kr_kr/bee-de-chaumet-ring-081933">
      <figure class="product__thumbnail product__thumbnail--desktop"></figure>
    </a>
    <div class="c-product-card__info u-bg-white">
      <div class="product__tag js-product-tag"><span class="u-gold-light">신제품</span></div>
      <a class="product__name u-expand u-inline-block u-blue" href="https://www.chaumet.com/kr_kr/bee-de-chaumet-ring-081933">
        <span>비 드 쇼메(Bee de Chaumet) 링</span>
        <span class="u-block c-product-card__title-second t-text t-text--sm">로즈 골드, 다이아몬드, 2.5mm</span>
      </a>
      <div class="c-product-card__price u-flex">
        <div class="price-box price-final_price" data-role="priceBox">
          <span class="normal-price">
            <span class="price-container price-final_price tax weee">
              <span data-price-amount="4680000" data-price-type="finalPrice" class="price-wrapper">
                <span class="price">₩4,680,000</span>
              </span>
            </span>
          </span>
        </div>
      </div>
    </div>
  </div>
</div>
"""

# 같은 상품의 PDP. JSON-LD Product가 없고, 갤러리 3번째부터는 src 없이 data-src만 있다.
_DETAIL_HTML = """
<html><head>
  <meta property="og:image" content="https://asset.chaumet.com/asset/770f/081933_primary.jpg">
</head><body>
  <div class="slider-img-product">
    <img data-src="https://asset.chaumet.com/asset/770f/081933_primary.jpg" src="https://asset.chaumet.com/asset/770f/081933_primary.jpg">
    <img data-src="https://asset.chaumet.com/asset/da14/081933_secondary.jpg" src="https://asset.chaumet.com/asset/da14/081933_secondary.jpg">
    <img data-src="https://asset.chaumet.com/asset/943a/081933_secondary_2.jpg">
    <img data-src="https://asset.chaumet.com/asset/040a/Chaumet-jewellery-Rings-Wedding-Bands-1-2.jpg">
  </div>
  <div class="variants-container u-relative">
    <div class="variants variants__one-value">
      <span class="variants__one-value__button">스톤 종류</span>
      <ul><li class="variant__item current"><a>다이아몬드</a></li></ul>
    </div>
    <div class="variants js-expandable fake-select-list-expandable variants__expandable u-marg-t-lg">
      <span class="js-expandable-btn is-open">메인 소재</span>
      <ul class="js-expandable-wrapper u-absolute u-none">
        <li class="u-bg-grey-light variant__item"><a href="/kr_kr/bee-de-chaumet-ring-081931">화이트 골드</a></li>
        <li class="u-bg-grey-light variant__item"><a href="/kr_kr/bee-de-chaumet-ring-081932">옐로우 골드</a></li>
        <li class="u-bg-grey-light variant__item current"><a href="/kr_kr/bee-de-chaumet-ring-081933">핑크 골드</a></li>
      </ul>
    </div>
  </div>
  <div class="informations-details">
    <p class="information__title">상세 설명</p>
    <div class="u-serif information__content">
      <div class="u-serif u-marg-t-xs">비 드 쇼메(Bee de Chaumet) 로즈 골드 링. 세미 파베 브릴리언트 컷 다이아몬드 세팅.</div>
    </div>
    <p class="informations-details__sku u-fz-11"><span>081933</span></p>
  </div>
  <div class="informations-block informations-block__first">
    <table class="table-informations u-pad-b-sm">
      <tbody>
        <tr><th>소재</th></tr>
        <tr><td>18kt 핑크 골드</td></tr>
        <tr><th>세팅</th></tr>
        <tr><td>0.21캐럿의 브릴리언트 컷 G VS+ 다이아몬드 14개</td></tr>
        <tr><th>쇼메 다이아몬드</th></tr>
        <tr><td>킴벌리 프로세스 인증</td></tr>
        <tr><th>세부사항</th></tr>
        <tr><td>폭 2.5 mm</td></tr>
      </tbody>
    </table>
  </div>
</body></html>
"""


class ChaumetScraperTest(unittest.TestCase):
    def _scraper(self) -> ChaumetScraper:
        return ChaumetScraper(None, _CONFIG)

    def test_extract_products_from_listing(self) -> None:
        products = self._scraper().extract_products_from_html(
            _LISTING_HTML, "Ring", "https://www.chaumet.com/kr_kr/jewellery/rings"
        )

        self.assertEqual(len(products), 1)
        # 카드 제목은 "상품명 + 소재" 두 span으로 나뉘어 있다 — 앞 span만 상품명
        self.assertEqual(products[0]["name"], "비 드 쇼메(Bee de Chaumet) 링")
        self.assertEqual(products[0]["reference"], "081933")
        self.assertEqual(products[0]["price"], 4680000)  # "As low as" 문구가 섞이지 않는다
        self.assertEqual(
            products[0]["url"], "https://www.chaumet.com/kr_kr/bee-de-chaumet-ring-081933"
        )

    def test_gallery_images_include_lazy_and_exclude_banner(self) -> None:
        result = self._scraper()._parse_detail_from_next_data(_DETAIL_HTML)

        self.assertEqual(
            result["image_urls"].split(", "),
            [
                "https://asset.chaumet.com/asset/770f/081933_primary.jpg",
                "https://asset.chaumet.com/asset/da14/081933_secondary.jpg",
                "https://asset.chaumet.com/asset/943a/081933_secondary_2.jpg",
            ],
        )

    def test_detail_selectors_fill_color_material_description(self) -> None:
        result: dict = {}
        self._scraper()._fill_from_selectors(_DETAIL_HTML, result)

        self.assertEqual(result["colors"], "핑크 골드")  # 스톤 종류의 current는 잡지 않는다
        self.assertEqual(result["material"], "18kt 핑크 골드\n0.21캐럿의 브릴리언트 컷 G VS+ 다이아몬드 14개")
        self.assertTrue(result["description"].startswith("비 드 쇼메"))
        self.assertNotIn("킴벌리", result["material"])


if __name__ == "__main__":
    unittest.main()
