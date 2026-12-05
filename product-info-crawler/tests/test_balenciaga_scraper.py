import unittest

from scrapers.balenciaga_scraper import BalenciagaScraper

_CONFIG = {
    "scraping_settings": {},
    "selectors": {
        "product_card": "ul.l-productgrid__inner > li.l-productgrid__item article.c-product",
        "name": ".c-product__name",
        "price": "p.c-price__value--current",
        "link": "a.c-product__focus",
        "colors": "a.c-swatches__item span.u-sronly",
    },
    "reference": {"source": "attr", "attrs": ["data-pid"]},
    "detail_selectors": {
        "material": "ul.c-product__detailinfo li",
        "sizes": ".c-product__sizeselector button.c-product__sizeitem",
    },
}

# 가방 PLP — 상품명이 h2, 색상 스와치 있음
_BAGS_HTML = """
<ul class="l-productgrid__inner">
  <li class="l-productgrid__item" data-index="1">
    <article class="c-product" data-pid="8657602ACFH1000" data-component="productTile">
      <div class="c-product__item">
        <div class="c-product__swatchinfo">
          <div class="c-swatches">
            <a href="/ko-kr/le-city-8657602ACFH1000.html?dwvar_8657602ACFH1000_color=1000" class="c-swatches__item">
              <span class="u-sronly"> 블랙 르 시티 백 미디엄 </span>
            </a>
            <a href="/ko-kr/le-city-8657602ACFH1000.html?dwvar_8657602ACFH1000_color=2221" class="c-swatches__item">
              <span class="u-sronly"> 브라운 르 시티 백 미디엄 </span>
            </a>
          </div>
        </div>
        <a class="c-product__focus" href="/ko-kr/%EB%A5%B4-%EC%8B%9C%ED%8B%B0-8657602ACFH1000.html" data-pid="8657602ACFH1000">
          <img class="c-product__image" src="https://balenciaga.dam.kering.com/asset/9515b28c/Small/8657602ACFH1000_F.jpg?v=3">
        </a>
        <div class="c-product__infos">
          <h2 class="c-product__name"> 르 시티 백 미디엄 </h2>
          <div class="c-product__colorstag"> 6 색상 </div>
          <div class="c-product__price c-price">
            <p class="c-price__value--current" content="4200000"> ₩ 4,200,000 </p>
          </div>
        </div>
      </div>
    </article>
  </li>
</ul>
"""

# 슈즈 PLP — 상품명이 h3, 스와치가 없는 카드가 섞여 있음
_SHOES_HTML = """
<ul class="l-productgrid__inner">
  <li class="l-productgrid__item">
    <article class="c-product" data-pid="832994WXLMC9050" data-component="productTile">
      <div class="c-product__swatchinfo">
        <div class="c-swatches">
          <a href="/ko-kr/3xl-832994WXLMC9050.html" class="c-swatches__item">
            <span class="u-sronly"> 블랙 3xl 레이스 스니커즈 </span>
          </a>
        </div>
      </div>
      <div class="c-product__size">
        <button class="c-product__sizeitem"> 35 <span class="u-sronly"> - 3xl 레이스 스니커즈 </span></button>
      </div>
      <a class="c-product__focus" href="/ko-kr/3xl-832994WXLMC9050.html"></a>
      <div class="c-product__infos">
        <h3 class="c-product__name"> 3xl 레이스 스니커즈 </h3>
        <div class="c-product__price c-price">
          <p class="c-price__value--current" content="1860000"> ₩ 1,860,000 </p>
        </div>
      </div>
    </article>
  </li>
  <li class="l-productgrid__item">
    <article class="c-product" data-pid="734731W3XGC9510" data-component="productTile">
      <a class="c-product__focus" href="/ko-kr/3xl-gel-734731W3XGC9510.html"></a>
      <div class="c-product__infos">
        <h3 class="c-product__name"> 3xl 젤 클리어솔 스니커즈 </h3>
        <div class="c-product__price c-price">
          <p class="c-price__value--current" content="1670000"> ₩ 1,670,000 </p>
        </div>
      </div>
    </article>
  </li>
</ul>
"""

# 추천 캐러셀 — 같은 c-product 카드지만 본문 그리드가 아니므로 제외되어야 한다
_CAROUSEL_HTML = """
<div class="c-recommendationscarousel__productslist l-productgrid">
  <ul class="c-recommendationscarousel__wrapper">
    <li class="l-productgrid__item c-recommendationscarousel__slide" data-pid="814259420">
      <article class="c-product" data-pid="814259420" data-component="productTile">
        <a class="c-product__focus" href="/ko-kr/le-city-small-814259420.html"></a>
        <div class="c-product__infos">
          <h2 class="c-product__name"> 르 시티 백 스몰 </h2>
          <p class="c-price__value--current" content="3600000"> ₩ 3,600,000 </p>
        </div>
      </article>
    </li>
  </ul>
</div>
"""

_DETAIL_HTML = """
<html><body>
  <script type="application/ld+json">
  {"@context": "https://schema.org", "@type": "Product",
   "name": "여성 르 시티 백 미디엄 블랙", "color": "블랙", "material": "", "sku": "814259403",
   "description": "발렌시아가 르 시티는 데일리 디자이너 백을 새롭게 정의합니다.",
   "image": "https://balenciaga.dam.kering.com/asset/3f1a91d3/eCom/8657602ACFH1000_F.jpg?v=2"}
  </script>
  <div class="c-product__shortdesc">
    <div class="c-product__detailinfo">• 아레나 램스킨<br>• 브라스 장식<br>• 제조국: 이탈리아</div>
    <ul class="c-product__detailinfo"><li> 소재: 램스킨, 코튼, 플렉시글라스 </li></ul>
  </div>
  <div class="l-pdp__sizes">
    <div class="c-product__sizeselector c-size" data-component="productSizes">
      <button class="c-product__sizeitem" data-attr-value="35"> FR/EUR 35 - KR 220 </button>
      <button class="c-product__sizeitem" data-attr-value="36"> FR/EUR 36 - KR 230 </button>
    </div>
  </div>
  <div class="c-product__size">
    <button class="c-product__sizeitem"> U <span class="u-sronly"> - 추천 상품 </span></button>
  </div>
</body></html>
"""


class BalenciagaScraperTest(unittest.TestCase):
    def _scraper(self) -> BalenciagaScraper:
        return BalenciagaScraper(None, _CONFIG)

    def test_extract_products_from_bags_listing(self) -> None:
        products = self._scraper().extract_products_from_html(
            _BAGS_HTML, "Bag(Woman)", "https://www.balenciaga.com/ko-kr/여성/여성-가방/핸드백"
        )

        self.assertEqual(len(products), 1)
        self.assertEqual(products[0]["name"], "르 시티 백 미디엄")
        self.assertEqual(products[0]["price"], 4200000)
        self.assertEqual(products[0]["reference"], "8657602ACFH1000")
        self.assertEqual(
            products[0]["url"],
            "https://www.balenciaga.com/ko-kr/%EB%A5%B4-%EC%8B%9C%ED%8B%B0-8657602ACFH1000.html",
        )

    def test_color_strips_trailing_product_name(self) -> None:
        products = self._scraper().extract_products_from_html(_BAGS_HTML, "Bag(Woman)", "https://x.com/c")

        self.assertEqual(products[0]["colors"], "블랙")

    def test_shoes_listing_uses_h3_name_and_skips_size_sronly(self) -> None:
        products = self._scraper().extract_products_from_html(_SHOES_HTML, "Shoes(Woman)", "https://x.com/c")

        self.assertEqual([p["name"] for p in products], ["3xl 레이스 스니커즈", "3xl 젤 클리어솔 스니커즈"])
        self.assertEqual(products[0]["colors"], "블랙")
        self.assertEqual(products[1]["colors"], "")  # 스와치가 없으면 빈값 — 사이즈 라벨을 색상으로 잘못 넣지 않는다

    def test_recommendation_carousel_is_not_collected(self) -> None:
        products = self._scraper().extract_products_from_html(_CAROUSEL_HTML, "Bag(Woman)", "https://x.com/c")

        self.assertEqual(products, [])

    def test_detail_from_json_ld_drops_numeric_sku(self) -> None:
        detail = self._scraper()._parse_detail_from_json_ld(_DETAIL_HTML)

        self.assertEqual(detail["colors"], "블랙")
        self.assertIn("르 시티", detail["description"])
        self.assertNotIn("reference", detail)  # 목록에서 얻은 스타일 코드를 덮어쓰면 안 된다

    def test_detail_selectors_fill_material_and_sizes(self) -> None:
        scraper = self._scraper()
        result = scraper._parse_detail_from_json_ld(_DETAIL_HTML)
        scraper._fill_from_selectors(_DETAIL_HTML, result)

        self.assertEqual(result["material"], "소재: 램스킨, 코튼, 플렉시글라스")
        self.assertEqual(result["sizes"], "FR/EUR 35 - KR 220, FR/EUR 36 - KR 230")


if __name__ == "__main__":
    unittest.main()
