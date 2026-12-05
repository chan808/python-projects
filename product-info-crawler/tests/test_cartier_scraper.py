import unittest

from scrapers.cartier_scraper import CartierScraper

_CONFIG = {
    "scraping_settings": {},
    "selectors": {
        "product_card": ".product-tile",
        "name": ".product-tile__name",
        "price": ".price__sales .value",
        "link": ".product-tile__anchor",
    },
    "reference": {"source": "attr", "attrs": ["data-pid"]},
}

# 실제 PLP 마크업에서 이미지 캐러셀과 quickshop 블록만 걷어낸 것.
# 셀렉터에 태그명을 붙이지 않는다 — 이름·소재가 p, 가격이 span으로 서로 다르다.
_CARD = """
<div class="product-grid__item col-6 col-md-3" data-tracking-context="Productlisting">
 <div class="product flex flex-grow-1 flex-direction-col ">
  <div class="product-tile product-tile--default flex flex-direction-col" itemscope itemtype="http://schema.org/Product"
       data-product-container="tile" data-product-tile="" data-pid="CRB4234200" data-tracking-id="CRB4234200">
   <div>
    <a class="product-tile__anchor" href="/ko-kr/%EC%A3%BC%EC%96%BC%EB%A6%AC/%EB%A7%81/%ED%8A%B8%EB%A6%AC%EB%8B%88%ED%8B%B0/%ED%8A%B8%EB%A6%AC%EB%8B%88%ED%8B%B0-%EB%A7%81-%ED%81%B4%EB%9E%98%EC%8B%9D-%EB%AA%A8%EB%8D%B8-CRB4234200.html"
       itemprop="url" aria-label="Images of 트리니티 링, 클래식 모델" data-tracking-id="CRB4234200">
     <img class="product-tile__packshots-img" itemprop="image" alt="트리니티 링, 클래식 모델"
          src="https://www.cartier.com/dw/image/v2/BGTJ_PRD/238dc62dc9b25322aedd24454d6959f6.png?sw=350&amp;sh=350">
    </a>
    <div class="product-tile__body" data-tracking-id="CRB4234200">
     <p class="product-tile__body-section product-tile__name text-line--large heading-type" itemprop="name">
      <a class="product-tile__anchor" href="/ko-kr/link.html" itemprop="url"> 트리니티 링, 클래식 모델 </a>
     </p>
     <p class="product-tile__body-section product-tile__material font-family--serif">
      <a class="product-tile__anchor" href="/ko-kr/link.html" itemprop="url"> 화이트 골드, 옐로우 골드, 핑크 골드 </a>
     </p>
     <div class="product-tile__body-section text-line--large">
      <div class="price flex--inline" data-product-component="price" itemprop="offers" itemscope itemtype="http://schema.org/Offer">
       <meta itemprop="priceCurrency" content="KRW">
       <span class="price__sales sales">
        <span class="value" itemprop="price" content="3700000"> ₩3,700,000 </span>
       </span>
      </div>
     </div>
    </div>
   </div>
  </div>
 </div>
</div>
"""

# PDP는 SSR. JSON-LD Product는 있지만 description이 금속 문자열이고 color/material/size 키가 없다.
_DETAIL_RING = """
<html><head>
<script type="application/ld+json">
{"@context":"https://schema.org/","@type":"Product","name":"트리니티 링, 클래식 모델",
 "description":"화이트 골드, 옐로우 골드, 핑크 골드","mpn":"CRB4234200","sku":"CRB4234200",
 "brand":{"@type":"Thing","name":"Cartier"},
 "image":["https://www.cartier.com/dw/image/v2/BGTJ_PRD/238dc62d.png?sw=750&sh=750",
          "https://www.cartier.com/dw/image/v2/BGTJ_PRD/6778189e.png?sw=750&sh=750"],
 "offers":{"@type":"Offer","priceCurrency":"KRW","price":"3700000"}}
</script>
</head><body>
<div class="pdp-main">
 <span class="pdp-main__description-full">
  <span>1924년, 루이 까르띠에는 세 개의 밴드가 서로 맞물려 움직이는 반지를 디자인했습니다.</span>
  <span><p class="pdp__product-spec">제품 설명:
   <ul class="format-bullet">
    <li>750/1000 화이트 골드, 750/1000 핑크 골드, 750/1000 옐로우 골드</li>
    <li>링 한 개의 폭: 3.2mm</li>
   </ul></p></span>
  <p class="pdp__product-spec"> 캐럿 중량, 스톤 개수, 제품 크기는 주문하신 사이즈에 따라 달라질 수 있습니다. </p>
 </span>
 <div class="pdp-main__section pdp-main__section--attributes pdp-select-size">
  <div class="product-attribute product-attribute--size" data-attr-group="size">
   <select id="productAttribute-CRB4234200-size">
    <option value="...dwvar_CRB4234200_size=" data-isselect-size="true"> 선택 </option>
    <option value="...dwvar_CRB4234200_size=44" data-attr-value="44"> 44 mm - 재입고알림 신청하기 </option>
    <option value="...dwvar_CRB4234200_size=45" data-attr-value="45"> 45 mm </option>
    <option value="...dwvar_CRB4234200_size=46" data-attr-value="46"> 46 mm </option>
   </select>
  </div>
 </div>
</div>
</body></html>
"""

# 브레이슬릿은 호수 셀렉터가 없고 체인 길이가 스펙 불릿에만 있다
_DETAIL_BRACELET = """
<html><head>
<script type="application/ld+json">
{"@context":"https://schema.org/","@type":"Product","name":"산토스 드 까르띠에 브레이슬릿, 체인형, 미디엄(medium) 모델",
 "description":"옐로우 골드","mpn":"CRB6021300","sku":"CRB6021300",
 "image":["https://www.cartier.com/dw/image/v2/BGTJ_PRD/4d986a01.png?sw=750&sh=750"]}
</script>
</head><body>
<div class="pdp-main">
 <span class="pdp-main__description-full">
  <span>체인은 까르띠에 스타일의 위대한 전통에 따라 완성된 기하학적인 모티프로 더욱 돋보입니다.</span>
  <span><p class="pdp__product-spec">제품 설명:
   <ul class="format-bullet">
    <li>750/1000 옐로우 골드</li>
    <li>체인 길이: 20cm</li>
   </ul></p></span>
 </span>
</div>
</body></html>
"""

_CATEGORY_URL = "https://www.cartier.com/ko-kr/%EC%A3%BC%EC%96%BC%EB%A6%AC/%EB%A7%81/?start=0&sz=400"


class CartierScraperTest(unittest.TestCase):
    def _scraper(self) -> CartierScraper:
        return CartierScraper(None, _CONFIG)

    def _parse(self, html: str) -> list[dict]:
        return self._scraper().extract_products_from_html(html, "Ring", _CATEGORY_URL)

    def test_extract_products_from_listing(self) -> None:
        products = self._parse(_CARD)

        self.assertEqual(len(products), 1)
        self.assertEqual(products[0]["name"], "트리니티 링, 클래식 모델")
        self.assertEqual(products[0]["reference"], "CRB4234200")
        self.assertEqual(products[0]["category"], "Ring")
        self.assertTrue(products[0]["url"].endswith("-CRB4234200.html"))
        self.assertNotIn("?", products[0]["url"])  # 카테고리 URL의 sz 파라미터가 딸려오면 안 됨

    def test_price_is_read_from_content_attribute(self) -> None:
        self.assertEqual(self._parse(_CARD)[0]["price"], 3700000)

    def test_duplicate_cards_are_deduplicated_by_url(self) -> None:
        self.assertEqual(len(self._parse(_CARD + _CARD)), 1)

    def test_ring_detail_maps_material_and_ring_sizes(self) -> None:
        result = self._scraper()._parse_detail_from_next_data(_DETAIL_RING)

        self.assertEqual(result["material"], "750/1000 화이트 골드, 750/1000 핑크 골드, 750/1000 옐로우 골드")
        self.assertEqual(result["sizes"], "44 mm, 45 mm, 46 mm")
        self.assertEqual(result["reference"], "CRB4234200")

    def test_json_ld_metal_string_does_not_become_description(self) -> None:
        result = self._scraper()._parse_detail_from_next_data(_DETAIL_RING)

        self.assertNotEqual(result["description"], "화이트 골드, 옐로우 골드, 핑크 골드")
        self.assertIn("1924년", result["description"])

    def test_dimension_bullet_is_excluded_from_material(self) -> None:
        self.assertNotIn("3.2mm", self._scraper()._parse_detail_from_next_data(_DETAIL_RING)["material"])

    def test_images_come_from_json_ld(self) -> None:
        result = self._scraper()._parse_detail_from_next_data(_DETAIL_RING)

        self.assertEqual(len(result["image_urls"].split(", ")), 2)

    def test_bracelet_without_size_selector_uses_chain_length(self) -> None:
        result = self._scraper()._parse_detail_from_next_data(_DETAIL_BRACELET)

        self.assertEqual(result["material"], "750/1000 옐로우 골드")
        self.assertEqual(result["sizes"], "체인 길이: 20cm")


if __name__ == "__main__":
    unittest.main()
