import unittest

from scrapers.bottega_scraper import BottegaScraper

_CONFIG = {
    "scraping_settings": {},
    "selectors": {
        "product_card": "div.c-product__wrapper",
        "name": "div.c-product__name",
        "price": "p.c-price__value--current",
        "link": "a.c-product__link.c-product__focus",
        "colors": "span.u-sronly",
    },
    "reference": {"source": "attr", "attrs": ["data-pid"]},
}

# 실제 PLP 마크업에서 이미지 캐러셀만 걷어낸 것. 공백/줄바꿈은 원본 그대로 둔다 —
# u-sronly 의 "{색상}\n{상품명}" 구조가 색상 추출 로직의 전제이기 때문.
_CARD = """
<div class="c-product__wrapper c-product__inner" id="766014VCPP11139" data-pid="766014VCPP11139" tabindex="-1">
    <a class="c-product__link c-product__focus" href="/ko-kr/small-andiamo-766014VCPP11139.html"
       itemprop="url" data-pid="766014VCPP11139" aria-label="스몰 안디아모">
        <span class="u-visually-hidden">
            스몰 안디아모
        </span>
    </a>
    <div class="c-product__infos">
        <div class="c-product__nameswatchwrapper">
            <div class="c-product__name text-truncate">
    스몰 안디아모
</div>
            <meta itemprop="name" content="스몰 안디아모">
            <div class="c-product__swatches">
                <div class="c-swatches">
                    <div class="c-swatches__item">
                        <span class="u-sronly">
                    블랙
                    스몰 안디아모
                </span>
                    </div>
                    <div class="c-swatches__morecolor">+6</div>
                </div>
            </div>
        </div>
        <div class="c-product__pricewrapper">
            <div class="c-product__price c-price" itemprop="offers">
                <p class="c-price__value--current" itemprop="price" content="7100000">
        ₩ 7,100,000
    </p>
            </div>
        </div>
    </div>
</div>
"""

_CATEGORY_URL = "https://www.bottegaveneta.com/ko-kr/women/handbags"


class BottegaScraperTest(unittest.TestCase):
    def _parse(self, html: str) -> list[dict]:
        return BottegaScraper(None, _CONFIG).extract_products_from_html(html, "Bag(Woman)", _CATEGORY_URL)

    def test_extract_products_from_listing(self) -> None:
        products = self._parse(_CARD)

        self.assertEqual(len(products), 1)
        self.assertEqual(products[0]["name"], "스몰 안디아모")
        self.assertEqual(products[0]["reference"], "766014VCPP11139")
        self.assertEqual(products[0]["category"], "Bag(Woman)")
        self.assertEqual(
            products[0]["url"],
            "https://www.bottegaveneta.com/ko-kr/small-andiamo-766014VCPP11139.html",
        )

    def test_price_is_read_from_content_attribute(self) -> None:
        # 표시 텍스트는 "₩ 7,100,000" 이지만 content 속성이 우선한다
        self.assertEqual(self._parse(_CARD)[0]["price"], 7100000)

    def test_color_strips_trailing_product_name(self) -> None:
        self.assertEqual(self._parse(_CARD)[0]["colors"], "블랙")

    def test_color_kept_as_is_when_name_not_suffixed(self) -> None:
        html = _CARD.replace("블랙\n                    스몰 안디아모", "블랙")

        self.assertEqual(self._parse(html)[0]["colors"], "블랙")

    def test_duplicate_cards_are_deduplicated_by_url(self) -> None:
        self.assertEqual(len(self._parse(_CARD + _CARD)), 1)


if __name__ == "__main__":
    unittest.main()
