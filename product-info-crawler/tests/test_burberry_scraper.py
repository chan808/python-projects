import unittest

from scrapers.burberry_scraper import BurberryScraper

_CONFIG = {
    "scraping_settings": {},
    "selectors": {
        "product_card": "li[data-test='product-card-v2']",
        "name": "h2.product-card-v2-title",
        "price": "span.product-card-v2-price__current",
        "link": "a.product-card-v2-anchor",
    },
    "reference": {"source": "regex", "target": "url", "pattern": r"-p(\d+)(?:\?|$)"},
    "detail_selectors": {
        "description": "li[data-test='productdetails'] .product-details-accordion__description",
        "material": "li[data-test='fabricandcare'] .product-details-accordion__description",
        "sizes": "li[data-test='sizeandfit'] .product-details-accordion__description",
    },
}

# 실제 PLP 마크업에서 이미지 캐러셀만 걷어낸 것. 스와치는 색상이 img.alt에만 있어
# 카드 단계에서는 색상을 뽑지 않는다 — 색상은 상세 JSON-LD에서 채워진다.
_CARD = """
<li class="product-listing-shelf__product-card" data-test="product-card-v2">
    <a aria-labelledby="product-card-v2-aria-label-81290621" class="cta-link-primary product-card-v2-anchor"
       href="/small-check-cotswolds-tote-p81290621">
        <div class="product-card-v2-info">
            <div class="product-card-v2-info__wrapper">
                <h2 id="carousel-title-81290621" aria-hidden="true" class="product-card-v2-title">스몰 체크 코츠월드 토트</h2>
                <div class="product-card-v2-price">
                    <span class="product-card-v2-price__current">₩3,320,000</span>
                </div>
            </div>
            <div class="product-card-v2-swatches">
                <ul class="product-card-v2-swatches__list">
                    <li class="product-card-v2-swatches__swatch product-card-v2-swatches__swatch--selected" data-id="81290621">
                        <div class="product-card-v2-swatches__item">
                            <img class="product-card-v2-swatches__item-inner" height="14" width="14"
                                 src="https://assets.burberry.com/is/image/Burberryltd/68C094B9" data-id="81290621" alt="솝 베이지">
                        </div>
                    </li>
                </ul>
                <span data-id="extraSwatches" class="product-card-v2-swatches__extra-swatches">+1</span>
            </div>
            <div id="product-card-v2-aria-label-81290621" class="product-card-v2-sr-only">스몰 체크 코츠월드 토트, ₩3,320,000</div>
        </div>
    </a>
</li>
"""

# 상세 페이지는 SSR — JSON-LD Product와 아코디언 마크업이 최초 HTML에 모두 들어 있다
_DETAIL = """
<html><head>
<script type="application/ld+json">
{"@context":"http://schema.org","@type":"Product","brand":{"@type":"Brand","name":"Burberry"},
 "url":"https://kr.burberry.com/small-check-cotswolds-tote-p81290621",
 "name":"스몰 체크 코츠월드 토트 (솝 베이지) - 여성, 가죽 | 공식 Burberry®",
 "color":"솝 베이지","material":"가죽","sku":"81290621",
 "image":"https://assets.burberry.com/is/image/Burberryltd/3157B74D",
 "description":"그레이니 송아지 가죽 소재로 이탈리아에서 제작된 클래식한 토트.",
 "offers":{"@type":"Offer","priceCurrency":"KRW","price":"3320000"}}
</script>
</head><body>
<ul class="product-details-accordion">
    <li class="product-details-accordion__item" data-test="productdetails">
        <div class="product-details-accordion__content"><ul>
            <li class="product-details-accordion__description"><span>그레이니 송아지 가죽 소재로 이탈리아에서 제작된 클래식한 토트.</span></li>
            <li class="product-details-accordion__description product-details-accordion__description--hyphen"><span>– 조절 가능한 탈착식 스트랩</span></li>
        </ul></div>
    </li>
    <li class="product-details-accordion__item" data-test="sizeandfit">
        <div class="product-details-accordion__content"><ul>
            <li class="product-details-accordion__description product-details-accordion__description--hyphen"><span>– 30.5 x 13 x 22.5cm</span></li>
            <li class="product-details-accordion__description product-details-accordion__description--hyphen"><span>– 손잡이 높이: 12cm</span></li>
        </ul></div>
    </li>
    <li class="product-details-accordion__item" data-test="fabricandcare">
        <div class="product-details-accordion__content"><ul>
            <li class="product-details-accordion__description product-details-accordion__description--hyphen"><span>– 겉감: 송아지 가죽 100%</span></li>
            <li class="product-details-accordion__description product-details-accordion__description--hyphen"><span>– 안감: 면 51%, 폴리에스테르 49%</span></li>
        </ul></div>
    </li>
</ul>
</body></html>
"""

_CATEGORY_URL = "https://kr.burberry.com/l/womens-bags/"


class BurberryScraperTest(unittest.TestCase):
    def _scraper(self) -> BurberryScraper:
        return BurberryScraper(None, _CONFIG)

    def _parse(self, html: str) -> list[dict]:
        return self._scraper().extract_products_from_html(html, "Bag(Woman)", _CATEGORY_URL)

    def test_extract_products_from_listing(self) -> None:
        products = self._parse(_CARD)

        self.assertEqual(len(products), 1)
        self.assertEqual(products[0]["name"], "스몰 체크 코츠월드 토트")
        self.assertEqual(products[0]["price"], 3320000)
        self.assertEqual(products[0]["category"], "Bag(Woman)")
        self.assertEqual(
            products[0]["url"],
            "https://kr.burberry.com/small-check-cotswolds-tote-p81290621",
        )

    def test_reference_is_product_id_after_p_suffix(self) -> None:
        self.assertEqual(self._parse(_CARD)[0]["reference"], "81290621")

    def test_reference_survives_query_string(self) -> None:
        html = _CARD.replace("-p81290621\"", "-p81290621?brbref=plp\"")

        self.assertEqual(self._parse(html)[0]["reference"], "81290621")

    def test_duplicate_cards_are_deduplicated_by_url(self) -> None:
        self.assertEqual(len(self._parse(_CARD + _CARD)), 1)

    def test_parse_detail_from_json_ld(self) -> None:
        result = self._scraper()._parse_detail_from_next_data(_DETAIL)

        self.assertEqual(result["colors"], "솝 베이지")
        self.assertEqual(result["material"], "가죽")
        self.assertEqual(result["reference"], "81290621")
        self.assertIn("그레이니 송아지 가죽", result["description"])
        self.assertEqual(result["image_urls"], "https://assets.burberry.com/is/image/Burberryltd/3157B74D")

    def test_sizes_come_from_accordion_selector(self) -> None:
        # JSON-LD에 size가 없으므로 base가 detail_selectors로 보완한다
        scraper = self._scraper()
        result = scraper._parse_detail_from_next_data(_DETAIL)
        self.assertNotIn("sizes", result)

        scraper._fill_from_selectors(_DETAIL, result)

        self.assertEqual(result["sizes"], "– 30.5 x 13 x 22.5cm, – 손잡이 높이: 12cm")

    def test_material_falls_back_to_accordion_when_json_ld_omits_it(self) -> None:
        # 코팅 캔버스 제품 등은 JSON-LD에 material 키가 아예 없다
        html = _DETAIL.replace('"material":"가죽",', "")
        scraper = self._scraper()
        result = scraper._parse_detail_from_next_data(html)

        scraper._fill_from_selectors(html, result)

        self.assertEqual(result["material"], "– 겉감: 송아지 가죽 100%\n– 안감: 면 51%, 폴리에스테르 49%")


if __name__ == "__main__":
    unittest.main()
