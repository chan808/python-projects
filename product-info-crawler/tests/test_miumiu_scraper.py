import json
import unittest
from pathlib import Path

from scrapers.miumiu_scraper import MiumiuScraper

_CONFIG = json.loads(
    (Path(__file__).resolve().parents[1] / "config" / "miumiu.json").read_text(encoding="utf-8")
)

# https://www.miumiu.com/kr/ko/bags/c/10268KR 의 첫 카드 (이미지 캐러셀 생략)
_LISTING_HTML = """
<div class="card-transition-wrapper">
  <article class="card bg-white w-full h-full lg:cursor-pointer relative card--has-after" data-page-number="0">
    <a href="/kr/ko/p/랑데뷰-가죽-백/5BC219_2BBL_F0316_V_OOO" class="h-full" target="_self">
      <div class="card__image-wrapper relative">
        <div class="text-caption text-black uppercase absolute top-2 left-2 z-1">FROM THE RUNWAY</div>
      </div>
      <div class="text-black pt-4 px-4 pb-8">
        <h3 class="card__title text-subtitle-small-lg mb-2">랑데뷰 가죽 백</h3>
        <div class="flex">
          <p class="card__price font-medium text-subtitle-small-lg">₩ 6,150,000</p>
        </div>
      </div>
    </a>
  </article>
</div>
"""

# 같은 상품의 PDP. Prada와 달리 JSON-LD Product에 description이 없어 설명도 셀렉터로 채운다.
_DETAIL_HTML = """
<html><head>
  <script type="application/ld+json">
  {
    "@context": "http://schema.org", "@type": "Product", "brand": "Miu Miu",
    "url": "https://www.miumiu.com/kr/ko/p/랑데뷰-가죽-백/5BC219_2BBL_F0316_V_OOO",
    "image": "https://www.miumiu.com/content/dam/miumiubkg_products/5/5BC/5BC219/2BBLF0316/5BC219_2BBL_F0316_V_OOO_SLF.jpg",
    "name": "랑데뷰 가죽 백",
    "mpn": "5BC219_2BBL_F0316_V_OOO", "sku": "5BC219_2BBL_F0316_V_OOO",
    "offers": {"@type": "Offer", "price": "6150000"}
  }
  </script>
  <script type="application/ld+json">
  {"@context": "http://schema.org", "@type": "ImageObject", "creator": "Miu Miu",
   "contentUrl": "https://www.miumiu.com/content/dam/miumiubkg_products/5/5BC/5BC219/2BBLF0316/5BC219_2BBL_F0316_V_OOO_SLF.jpg",
   "name": "Miu Miu 랑데뷰 가죽 백 1"}
  </script>
  <script type="application/ld+json">
  {"@context": "http://schema.org", "@type": "ImageObject", "creator": "Miu Miu",
   "contentUrl": "https://www.miumiu.com/content/dam/miumiubkg_products/5/5BC/5BC219/2BBLF0316/5BC219_2BBL_F0316_V_OOO_SLR.jpg",
   "name": "Miu Miu 랑데뷰 가죽 백 2"}
  </script>
</head><body>
  <div class="w-full flex flex-col">
    <div class="flex flex-row">
      <p class="text-black font-medium lg:uppercase text-subtitle-big">색상:</p>
      <p class="relative flex-grow"><span class="ml-2 text-subtitle-big block text-black font-normal">오크</span></p>
    </div>
    <div class="color-picker__wrapper flex flex-row flex-nowrap items-center mt-2">
      <span class="ml-2 lg:ml-0">
        <a href="/kr/ko/p/랑데뷰-가죽-백/5BC219_2BBL_F0002_V_OOO" class="block p-2 color-picker-item__active-area"
           title="이 컬러로 제품 보기 블랙"></a>
      </span>
    </div>
  </div>
  <div class="drawer--product-details">
    <div class="drawer-content drawer__spacing-details">
      <div class="drawer-content-body h-full overflow-auto">
        <div class="flex flex-col text-black px-0 lg:px-10 pb-2">
          <div class="flex flex-col gap-4 pb-8 px-6 lg:px-0">
            <h2 class="text-h3 lg:text-h3-lg font-semibold">제품 상세 정보</h2>
            <p class="text-subtitle-big -mt-2 whitespace-pre-wrap">런웨이에 선보인 2011년 아카이브 디자인에서 영감을 받은 랑데뷰 백은 여유로운 호보 실루엣이 돋보입니다.</p>
            <div>
              <ul class="ml-sp-26 list-disc text-subtitle-big">
                <li>제품 코드: 5BC219_2BBL_F0316_V_OOO</li>
                <li>브레이드 디테일이 있는 가죽 핸들</li>
              </ul>
            </div>
            <div class="text-subtitle-big">
              <div>높이 33 cm</div><div>폭 39.5 cm</div><div>깊이 15 cm</div>
            </div>
            <p class="text-subtitle-big -mt-2 whitespace-pre-wrap"></p>
            <ul class="ml-sp-26 list-disc text-subtitle-big manufacturer-info">
              <li>제조자명: Prada SpA</li>
            </ul>
          </div>
          <div class="accordion w-full relative overflow-y-auto">
            <div class="accordion__content flex flex-col w-full mt-6" style="display: none;">
              <p class="text-subtitle-big w-11/12"></p>
              <div class="flex flex-col gap-6">
                <div><p class="text-subtitle-big whitespace-pre-wrap">주 소재: 양가죽</p></div>
                <div><p class="text-subtitle-big whitespace-pre-wrap">제품의 품질을 오래 유지하기 위해 다음의 케어 가이드를 권장드립니다.</p></div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</body></html>
"""


class MiumiuScraperTest(unittest.TestCase):
    def _scraper(self) -> MiumiuScraper:
        return MiumiuScraper(None, _CONFIG)

    def test_extract_products_from_listing(self) -> None:
        products = self._scraper().extract_products_from_html(
            _LISTING_HTML, "Bag(Woman)", "https://www.miumiu.com/kr/ko/bags/c/10268KR"
        )

        self.assertEqual(len(products), 1)
        self.assertEqual(products[0]["name"], "랑데뷰 가죽 백")
        self.assertEqual(products[0]["reference"], "5BC219_2BBL_F0316_V_OOO")
        self.assertEqual(products[0]["price"], 6150000)
        self.assertEqual(
            products[0]["url"],
            "https://www.miumiu.com/kr/ko/p/랑데뷰-가죽-백/5BC219_2BBL_F0316_V_OOO",
        )

    def test_page_url(self) -> None:
        base = "https://www.miumiu.com/kr/ko/bags/c/10268KR"
        self.assertEqual(MiumiuScraper._page_url(base, 1), base)
        self.assertEqual(MiumiuScraper._page_url(base, 2), base + "/page/2")

    def test_parse_detail_collects_all_image_objects(self) -> None:
        result = self._scraper()._parse_detail_from_next_data(_DETAIL_HTML)

        self.assertEqual(result["reference"], "5BC219_2BBL_F0316_V_OOO")
        self.assertNotIn("description", result)  # JSON-LD Product에 description이 없다
        self.assertEqual(
            result["image_urls"].split(", "),
            [
                "https://www.miumiu.com/content/dam/miumiubkg_products/5/5BC/5BC219/2BBLF0316/5BC219_2BBL_F0316_V_OOO_SLF.jpg",
                "https://www.miumiu.com/content/dam/miumiubkg_products/5/5BC/5BC219/2BBLF0316/5BC219_2BBL_F0316_V_OOO_SLR.jpg",
            ],
        )

    def test_detail_selectors_fill_description_color_material_sizes(self) -> None:
        result: dict = {}
        self._scraper()._fill_from_selectors(_DETAIL_HTML, result)

        self.assertTrue(result["description"].startswith("런웨이에 선보인"))
        self.assertEqual(result["colors"], "오크")
        self.assertEqual(result["material"], "주 소재: 양가죽")  # 케어 가이드는 제외
        self.assertEqual(result["sizes"], "높이 33 cm, 폭 39.5 cm, 깊이 15 cm")


if __name__ == "__main__":
    unittest.main()
