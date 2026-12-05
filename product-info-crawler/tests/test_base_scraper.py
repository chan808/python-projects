import unittest

from scrapers.base_scraper import BaseScraper

_SELECTORS = {
    "product_card": "div.card",
    "name": "h2.name",
    "price": "span.price",
    "link": "a.link",
}

_LISTING_HTML = """
<div class="card" data-pid="640858VCPP01000">
  <a class="link" href="/ko-kr/bag-p-640858">
    <h2 class="name">인트레치아토 백</h2>
    <span class="price">₩4,850,000</span>
  </a>
  <span class="sr">파루도 인트레치아토 백</span>
</div>
<div class="card" data-pid="717587V2HL0">
  <a class="link" href="/ko-kr/wallet-p-717587">
    <h2 class="name">지갑</h2>
    <span class="price">₩1,120,000</span>
  </a>
</div>
"""


def _scraper(**config) -> BaseScraper:
    base = {"scraping_settings": {}, "selectors": dict(_SELECTORS)}
    base.update(config)
    return BaseScraper(None, base)


class ExtractProductsBySelectorsTest(unittest.TestCase):
    def test_defaults_to_selector_based_extraction(self) -> None:
        products = _scraper().extract_products_from_html(
            _LISTING_HTML, "Bag(Woman)", "https://www.bottegaveneta.com/ko-kr/bags"
        )

        self.assertEqual(len(products), 2)
        self.assertEqual(products[0]["name"], "인트레치아토 백")
        self.assertEqual(products[0]["price"], 4850000)
        self.assertEqual(products[0]["url"], "https://www.bottegaveneta.com/ko-kr/bag-p-640858")
        self.assertEqual(products[0]["category"], "Bag(Woman)")

    def test_reference_from_attr_rule(self) -> None:
        scraper = _scraper(reference={"source": "attr", "attrs": ["data-pid"]})
        products = scraper.extract_products_from_html(_LISTING_HTML, "Bag(Woman)", "https://x.com/c")

        self.assertEqual(products[0]["reference"], "640858VCPP01000")
        self.assertEqual(products[1]["reference"], "717587V2HL0")

    def test_reference_from_regex_on_url_uses_capture_group(self) -> None:
        scraper = _scraper(reference={"source": "regex", "target": "url", "pattern": r"-p-(\d+)$"})
        products = scraper.extract_products_from_html(_LISTING_HTML, "Bag(Woman)", "https://x.com/c")

        self.assertEqual(products[0]["reference"], "640858")

    def test_reference_regex_without_capture_group_returns_full_match(self) -> None:
        scraper = _scraper(reference={"source": "regex", "target": "any", "pattern": r"[A-Z][0-9]{4}[0-9A-Z]"})
        products = scraper.extract_products_from_html(
            '<div class="card" data-sku="M46990-noise"><a class="link" href="/x">'
            '<h2 class="name">n</h2><span class="price">₩10</span></a></div>',
            "Bag(Woman)",
            "https://x.com/c",
        )

        self.assertEqual(products[0]["reference"], "M46990")

    def test_reference_regex_uses_first_group_when_multiple_groups_exist(self) -> None:
        scraper = _scraper(
            reference={
                "source": "regex",
                "target": "url",
                "pattern": r"-p-([A-Z]+)-(\d+)$",
            }
        )
        products = scraper.extract_products_from_html(
            _LISTING_HTML.replace("-p-640858", "-p-STYLE-2026", 1),
            "Bag(Woman)",
            "https://x.com/c",
        )

        self.assertEqual(products[0]["reference"], "STYLE")

    def test_no_reference_rule_yields_empty_string(self) -> None:
        products = _scraper().extract_products_from_html(_LISTING_HTML, "Bag(Woman)", "https://x.com/c")

        self.assertEqual(products[0]["reference"], "")

    def test_card_colors_selector_is_optional(self) -> None:
        selectors = dict(_SELECTORS, colors="span.sr")
        products = _scraper(selectors=selectors).extract_products_from_html(
            _LISTING_HTML, "Bag(Woman)", "https://x.com/c"
        )

        self.assertEqual(products[0]["colors"], "파루도 인트레치아토 백")
        self.assertEqual(products[1]["colors"], "")

    def test_cards_without_name_are_skipped(self) -> None:
        products = _scraper().extract_products_from_html(
            '<div class="card"><a class="link" href="/x"></a></div>', "Bag(Woman)", "https://x.com/c"
        )

        self.assertEqual(products, [])

    def test_price_content_decimal_is_not_multiplied(self) -> None:
        html = (
            '<div class="card"><a class="link" href="/x">'
            '<h2 class="name">n</h2><span class="price" content="1900000.00">'
            "₩1,900,000</span></a></div>"
        )

        products = _scraper().extract_products_from_html(
            html, "Bag(Woman)", "https://x.com/c"
        )

        self.assertEqual(products[0]["price"], 1900000)


class BaseNormalizationTest(unittest.TestCase):
    def test_json_ld_numeric_prices_keep_integer_value(self) -> None:
        scraper = _scraper()

        self.assertEqual(scraper._parse_price_value(1900000.0), 1900000)
        self.assertEqual(scraper._parse_price_value("1900000.00"), 1900000)
        self.assertEqual(scraper._parse_price_value("₩1,900,000"), 1900000)
        self.assertEqual(scraper._parse_price_value("1.900.000,00 KRW"), 1900000)

    def test_deduplication_keeps_distinct_products_without_urls(self) -> None:
        products = [
            {"name": "A", "reference": "A1", "url": ""},
            {"name": "B", "reference": "B1", "url": ""},
            {"name": "anonymous 1", "reference": "", "url": ""},
            {"name": "anonymous 2", "reference": "", "url": ""},
        ]

        result = _scraper()._deduplicate_by_url(products)

        self.assertEqual(
            [product["name"] for product in result],
            ["A", "B", "anonymous 1", "anonymous 2"],
        )

    def test_deduplication_uses_reference_before_shared_url(self) -> None:
        products = [
            {"name": "Variant A", "reference": "A1", "url": "https://x/p"},
            {"name": "Variant B", "reference": "B1", "url": "https://x/p"},
            {"name": "Duplicate A", "reference": "A1", "url": "https://x/p?a=1"},
        ]

        result = _scraper()._deduplicate_by_url(products)

        self.assertEqual(
            [product["name"] for product in result], ["Variant A", "Variant B"]
        )


class ParseDetailFromJsonLdTest(unittest.TestCase):
    def test_extracts_schema_org_product_fields(self) -> None:
        html = """
        <script type="application/ld+json">
        {"@context":"https://schema.org","@type":"Product","name":"백",
         "sku":"640858VCPP01000","description":"인트레치아토 가죽 백.",
         "color":"파루도","material":["카프스킨","골드 마감"],"size":"25 x 18 x 9 cm",
         "image":["https://img/a.jpg","https://img/b.jpg"]}
        </script>
        """
        result = _scraper()._parse_detail_from_json_ld(html)

        self.assertEqual(result["description"], "인트레치아토 가죽 백.")
        self.assertEqual(result["reference"], "640858VCPP01000")
        self.assertEqual(result["colors"], "파루도")
        self.assertEqual(result["material"], "카프스킨, 골드 마감")
        self.assertEqual(result["sizes"], "25 x 18 x 9 cm")
        self.assertEqual(result["image_urls"], "https://img/a.jpg, https://img/b.jpg")

    def test_finds_product_inside_graph(self) -> None:
        html = """
        <script type="application/ld+json">
        {"@graph":[{"@type":"WebPage"},{"@type":"Product","name":"백","sku":"ABC123"}]}
        </script>
        """
        self.assertEqual(_scraper()._parse_detail_from_json_ld(html)["reference"], "ABC123")

    def test_skips_malformed_script_and_continues(self) -> None:
        html = """
        <script type="application/ld+json">{ not json </script>
        <script type="application/ld+json">{"@type":"Product","name":"백","sku":"ABC123"}</script>
        """
        self.assertEqual(_scraper()._parse_detail_from_json_ld(html)["reference"], "ABC123")

    def test_returns_empty_dict_when_no_product(self) -> None:
        self.assertEqual(_scraper()._parse_detail_from_json_ld("<html></html>"), {})

    def test_html_in_description_is_converted_to_lines(self) -> None:
        html = (
            '<script type="application/ld+json">'
            '{"@type":"Product","name":"백","description":"• 인트레치아토 가죽 백<br>• 자석 잠금장치"}'
            "</script>"
        )

        self.assertEqual(
            _scraper()._parse_detail_from_json_ld(html)["description"],
            "• 인트레치아토 가죽 백\n• 자석 잠금장치",
        )

    def test_next_data_parser_falls_back_to_json_ld(self) -> None:
        html = '<script type="application/ld+json">{"@type":"Product","name":"백","color":"파루도"}</script>'

        self.assertEqual(_scraper()._parse_detail_from_next_data(html)["colors"], "파루도")

    def test_next_data_parser_extracts_common_product_fields(self) -> None:
        html = """
        <script id="__NEXT_DATA__" type="application/json">
        {"props":{"pageProps":{"product":{
          "name":"백","description":"설명","sku":"SKU-1",
          "color":["Black","Gold"],"materials":["Leather","Brass"],
          "sizes":["S","M"],"images":["https://img.test/a.jpg"]
        }}}}
        </script>
        """

        result = _scraper()._parse_detail_from_next_data(html)

        self.assertEqual(result["reference"], "SKU-1")
        self.assertEqual(result["colors"], "Black, Gold")
        self.assertEqual(result["material"], "Leather, Brass")
        self.assertEqual(result["sizes"], "S, M")


class EnrichWithDetailsTest(unittest.TestCase):
    """상세 sku가 목록 레퍼런스를 덮어쓰지 않아야 한다 (Bottega: data-pid ≠ JSON-LD sku)."""

    def _enrich(self, product: dict, detail: dict) -> dict:
        scraper = _scraper(scraping_settings={"fetch_detail": True})
        scraper.parse_detail = lambda url: detail
        enriched, _ = scraper.enrich_with_details([product])
        return enriched[0]

    def test_listing_reference_wins_over_detail_sku(self) -> None:
        product = self._enrich(
            {"url": "https://x/p", "reference": "766014VCPP11139"},
            {"reference": "813122207", "colors": "블랙"},
        )

        self.assertEqual(product["reference"], "766014VCPP11139")
        self.assertEqual(product["colors"], "블랙")

    def test_detail_sku_fills_empty_listing_reference(self) -> None:
        product = self._enrich({"url": "https://x/p", "reference": ""}, {"reference": "813122207"})

        self.assertEqual(product["reference"], "813122207")

    def test_post_detail_failure_removes_stale_done_marker(self) -> None:
        scraper = _scraper(scraping_settings={"fetch_detail": True})
        scraper.parse_detail = lambda url: {"description": "상세"}
        scraper._write_diag = lambda *args: (_ for _ in ()).throw(RuntimeError("disk"))

        products, failures = scraper.enrich_with_details(
            [{"url": "https://x/p", "reference": "A1"}]
        )

        self.assertEqual(failures, 1)
        self.assertEqual(products[0]["_detail_status"], "failed")
        self.assertNotIn("_detail_done", products[0])


class FillFromSelectorsTest(unittest.TestCase):
    def test_lazy_image_prefers_real_data_src_over_placeholder_src(self) -> None:
        scraper = _scraper(detail_selectors={"images": "img.product"})
        result: dict = {}

        scraper._fill_from_selectors(
            '<img class="product" src="data:image/gif;base64,placeholder" '
            'data-src="https://img.example.test/real.jpg">',
            result,
        )

        self.assertEqual(result["image_urls"], "https://img.example.test/real.jpg")

    def test_fills_colors_and_material_from_detail_selectors(self) -> None:
        scraper = _scraper(detail_selectors={"colors": "span.color", "material": "ul.spec li"})
        result: dict = {}
        scraper._fill_from_selectors(
            '<span class="color">파루도</span><ul class="spec"><li>카프스킨</li><li>골드 마감</li></ul>',
            result,
        )

        self.assertEqual(result["colors"], "파루도")
        self.assertEqual(result["material"], "카프스킨\n골드 마감")

    def test_does_not_overwrite_existing_values(self) -> None:
        scraper = _scraper(detail_selectors={"colors": "span.color"})
        result = {"colors": "기존값"}
        scraper._fill_from_selectors('<span class="color">파루도</span>', result)

        self.assertEqual(result["colors"], "기존값")


class BotDetectionTest(unittest.TestCase):
    def test_normal_distilled_product_copy_is_not_a_bot_marker(self) -> None:
        scraper = _scraper()

        self.assertIsNone(
            scraper._detect_block_reason("carefully distilled botanical essence")
        )
        self.assertEqual(
            scraper._detect_block_reason('<div id="distil_r_captcha"></div>'),
            "advanced_bot_shield",
        )


if __name__ == "__main__":
    unittest.main()
