import json
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from scrapers.prada_scraper import PradaScraper

_CONFIG = json.loads(
    (Path(__file__).resolve().parents[1] / "config" / "prada.json").read_text(encoding="utf-8")
)

# https://www.prada.com/kr/ko/womens/bags/c/10062KR 의 첫 카드 (이미지 영역 생략)
_LISTING_HTML = """
<ol class="products-grid" id="product_grid">
  <li class="w-full h-auto lg:h-full">
    <div class="card-transition-wrapper bg-white w-full h-full">
      <article class="product-card" data-element="plp-card" data-page-number="0">
        <a href="/kr/ko/p/프라다-버클-백-스몰-가죽-벨트-백/1BA502_2CY9_F0002_V_OBO"
           class="h-full product-card__link" target="_self"
           aria-label="FROM THE RUNWAY Prada Buckle small leather bag with belt ₩ 6.000.000 이용 가능 2 색상, 색상: Black">
          <div class="product-card__details">
            <h3 class="product-card__name" data-element="plp-card-title">프라다 버클 백 스몰 가죽 벨트 백</h3>
            <div class="product-card__price" data-element="plp-card-price-container">
              <p class="product-card__price--new" data-element="plp-card-price">₩ 6.000.000</p>
            </div>
            <div class="product-card__colors"></div>
          </div>
        </a>
      </article>
    </div>
  </li>
</ol>
"""


class _ImmediateWait:
    def __init__(self, driver, _timeout):
        self.driver = driver

    def until(self, predicate):
        result = predicate(self.driver)
        if not result:
            raise TimeoutError("listing cards did not appear")
        return result


class _PagingDriver:
    def __init__(self, outcomes: dict[str, list[bool]], html_by_url: dict[str, str]):
        self.outcomes = {url: list(values) for url, values in outcomes.items()}
        self.html_by_url = html_by_url
        self.calls: list[str] = []
        self.page_source = ""
        self._loaded = False

    def get(self, url: str) -> None:
        self.calls.append(url)
        values = self.outcomes.get(url, [])
        self._loaded = values.pop(0) if values else False
        self.page_source = (
            self.html_by_url.get(url, "")
            if self._loaded
            else "<html><body>temporary render failure</body></html>"
        )

    def find_elements(self, _by, selector: str):
        if self._loaded and selector == _CONFIG["selectors"]["product_card"]:
            return [object()]
        return []

# 같은 상품의 PDP. JSON-LD는 대표 이미지 1장만 들고 있고 갤러리는 ImageObject 노드로 분리돼 있다.
_DETAIL_HTML = """
<html><head>
  <script type="application/ld+json">
  {
    "@context": "http://schema.org", "@type": "Product",
    "brand": {"@type": "Brand", "name": "Prada"},
    "url": "https://www.prada.com/kr/ko/p/프라다-버클-백-스몰-가죽-벨트-백/1BA502_2CY9_F0002_V_OBO",
    "image": "https://www.prada.com/content/dam/pradabkg_products/1/1BA/1BA502/2CY9F0002/1BA502_2CY9_F0002_V_OBO_SLF.jpg",
    "name": "프라다 버클 백 스몰 가죽 벨트 백",
    "description": "버클이 달린 장식 벨트---가죽 핸들---메탈 하드웨어",
    "mpn": "1BA502_2CY9_F0002_V_OBO", "sku": "1BA502_2CY9_F0002_V_OBO",
    "offers": {"@type": "Offer", "price": "6000000", "priceCurrency": "KRW"}
  }
  </script>
  <script type="application/ld+json">
  {"@context": "http://schema.org", "@type": "ImageObject", "creator": "Prada",
   "contentUrl": "https://www.prada.com/content/dam/pradabkg_products/1/1BA/1BA502/2CY9F0002/1BA502_2CY9_F0002_V_OBO_SLF.jpg",
   "name": "Prada 프라다 버클 백 스몰 가죽 벨트 백 1"}
  </script>
  <script type="application/ld+json">
  {"@context": "http://schema.org", "@type": "ImageObject", "creator": "Prada",
   "contentUrl": "https://www.prada.com/content/dam/pradabkg_products/1/1BA/1BA502/2CY9F0002/1BA502_2CY9_F0002_V_OBO_MDL.jpg",
   "name": "Prada 프라다 버클 백 스몰 가죽 벨트 백 2"}
  </script>
</head><body>
  <div class="lg:pt-0 mb-4 lg:mb-6 pt-4" data-element="colorpicker">
    <div class="w-full flex flex-col items-start">
      <div class="block mb-sp-8 lg:mb-sp-12 leading-none">
        <p class="inline text-paragraph-medium font-medium capitalize">색상</p>
        <p class="inline relative w-full ml-sp-8 text-paragraph-medium font-normal">블랙</p>
      </div>
      <div class="color-picker__wrapper">
        <a href="/kr/ko/p/프라다-버클-백-스몰-가죽-벨트-백/1BA502_2CY9_F0002_V_OBO"
           title="블랙" data-element="colorpicker-dot"></a>
      </div>
    </div>
  </div>
  <div class="product-details-wrapper" data-element="product-details-component">
    <div data-element="product-details" class="flex flex-col gap-[24px] lg:pb-6 pb-8">
      <h2 class="text-paragraph-medium lg:text-h3 font-medium">제품 상세정보</h2>
      <p class="text-paragraph-medium lg:text-h3 font-normal whitespace-pre-wrap">깔끔한 라인과 세련된 요소를 통해 단순함과 디테일이 조화를 이룹니다.</p>
      <div class="flex flex-col gap-6">
        <ul class="ml-sp-26 list-disc text-paragraph-medium lg:text-h3 font-normal">
          <li>제품 코드: 1BA502_2CY9_F0002_V_OBO</li>
          <li>버클이 달린 장식 벨트</li>
        </ul>
        <div class="grid gap-x-8 gap-y-6 grid-cols-[auto,_1fr]">
          <p class="text-paragraph-medium lg:text-h3 text-grey font-normal">치수</p>
          <ul class="text-paragraph-medium lg:text-h3 font-normal">
            <li>높이: 15 cm</li><li>폭: 22 cm</li><li>길이: 11 cm</li>
          </ul>
        </div>
        <ul class="ml-sp-26 mt-sp-32 list-disc manufacturer-info">
          <li>제조자명: Prada SpA</li>
        </ul>
      </div>
      <p class="text-paragraph-medium lg:text-h3 font-normal whitespace-pre-wrap"></p>
    </div>
    <div class="accordion border-t-0" data-element="materials-and-care-accordion">
      <div class="accordion__content" data-element="accordion-content" style="display: none;">
        <div data-element="materials-and-care" class="flex flex-col gap-6">
          <p class="text-paragraph-medium lg:text-h3 font-normal whitespace-pre-wrap">주 소재: 송아지 가죽</p>
          <p class="text-paragraph-medium lg:text-h3 font-normal whitespace-pre-wrap">제품의 품질을 오래 유지하기 위해 다음의 케어 가이드를 권장드립니다.</p>
        </div>
      </div>
    </div>
  </div>
</body></html>
"""


class PradaScraperTest(unittest.TestCase):
    def _scraper(self) -> PradaScraper:
        return PradaScraper(None, _CONFIG)

    def test_extract_products_from_listing(self) -> None:
        products = self._scraper().extract_products_from_html(
            _LISTING_HTML, "Bag(Woman)", "https://www.prada.com/kr/ko/womens/bags/c/10062KR"
        )

        self.assertEqual(len(products), 1)
        self.assertEqual(products[0]["name"], "프라다 버클 백 스몰 가죽 벨트 백")
        self.assertEqual(products[0]["reference"], "1BA502_2CY9_F0002_V_OBO")
        self.assertEqual(products[0]["price"], 6000000)  # 천 단위 구분자가 점(.)이다
        self.assertEqual(
            products[0]["url"],
            "https://www.prada.com/kr/ko/p/프라다-버클-백-스몰-가죽-벨트-백/1BA502_2CY9_F0002_V_OBO",
        )

    def test_page_url(self) -> None:
        base = "https://www.prada.com/kr/ko/womens/bags/c/10062KR"
        self.assertEqual(PradaScraper._page_url(base, 1), base)
        self.assertEqual(PradaScraper._page_url(base, 2), base + "/page/2")
        self.assertEqual(PradaScraper._page_url(base + "/", 3), base + "/page/3")

    def test_parse_category_retries_one_transient_page_timeout(self) -> None:
        base_url = "https://www.prada.com/kr/ko/womens/bags/c/test"
        page_one = PradaScraper._page_url(base_url, 1)
        page_two = PradaScraper._page_url(base_url, 2)
        second_html = _LISTING_HTML.replace(
            "1BA502_2CY9_F0002_V_OBO", "1BA503_2CY9_F0002_V_OBO"
        )
        driver = _PagingDriver(
            {page_one: [True], page_two: [False, True]},
            {page_one: _LISTING_HTML, page_two: second_html},
        )
        config = deepcopy(_CONFIG)
        config["scraping_settings"].update(
            {
                "max_pages": 2,
                "max_products_per_category": 2,
                "scroll_pause_time": 0,
                "initial_wait_sec": 1,
            }
        )
        scraper = PradaScraper(driver, config)

        with patch("scrapers.prada_group.WebDriverWait", _ImmediateWait):
            products = scraper.parse_category("Bag", base_url)

        self.assertEqual(len(products), 2)
        self.assertEqual(driver.calls.count(page_two), 2)
        self.assertEqual(scraper.last_scroll_note, "")

    def test_parse_category_marks_partial_after_repeated_later_page_timeout(self) -> None:
        base_url = "https://www.prada.com/kr/ko/womens/bags/c/test"
        page_one = PradaScraper._page_url(base_url, 1)
        page_two = PradaScraper._page_url(base_url, 2)
        driver = _PagingDriver(
            {page_one: [True], page_two: [False, False]},
            {page_one: _LISTING_HTML},
        )
        config = deepcopy(_CONFIG)
        config["scraping_settings"].update(
            {
                "max_pages": 2,
                "max_products_per_category": 0,
                "scroll_pause_time": 0,
                "initial_wait_sec": 1,
            }
        )
        scraper = PradaScraper(driver, config)

        with patch("scrapers.prada_group.WebDriverWait", _ImmediateWait):
            products = scraper.parse_category("Bag", base_url)

        self.assertEqual(len(products), 1)
        self.assertEqual(driver.calls.count(page_two), 2)
        self.assertIn("2페이지", scraper.last_scroll_note)
        self.assertIn("2회", scraper.last_scroll_note)

    def test_parse_detail_uses_json_ld_and_all_image_objects(self) -> None:
        result = self._scraper()._parse_detail_from_next_data(_DETAIL_HTML)

        self.assertEqual(result["reference"], "1BA502_2CY9_F0002_V_OBO")
        self.assertTrue(result["description"].startswith("버클이 달린 장식 벨트"))
        self.assertEqual(
            result["image_urls"].split(", "),
            [
                "https://www.prada.com/content/dam/pradabkg_products/1/1BA/1BA502/2CY9F0002/1BA502_2CY9_F0002_V_OBO_SLF.jpg",
                "https://www.prada.com/content/dam/pradabkg_products/1/1BA/1BA502/2CY9F0002/1BA502_2CY9_F0002_V_OBO_MDL.jpg",
            ],
        )

    def test_detail_selectors_fill_color_material_sizes(self) -> None:
        result: dict = {}
        self._scraper()._fill_from_selectors(_DETAIL_HTML, result)

        self.assertEqual(result["colors"], "블랙")
        self.assertEqual(result["material"], "주 소재: 송아지 가죽")  # 케어 가이드는 제외
        self.assertEqual(result["sizes"], "높이: 15 cm, 폭: 22 cm, 길이: 11 cm")
        self.assertTrue(result["description"].startswith("깔끔한 라인과"))


if __name__ == "__main__":
    unittest.main()
