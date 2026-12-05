from contextlib import nullcontext
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import load_workbook
from streamlit.testing.v1 import AppTest
from crawler_core.checkpoints import CheckpointStore
from crawler_core.inventory_runner import InventoryRequest, InventoryRunner, load_inventory_tasks
from crawler_core.lv_catalog_import import read_selected_catalogs
from crawler_core.run_types import CrawlRequest
from crawler_core.runner import CrawlRunner
from crawler_core.storage import ExcelProductStore
from scrapers.lv_scraper import LvScraper
from utils.config_loader import load_brand_config
from utils.stock_excel import lv_inventory_checklist


ROOT = Path(__file__).resolve().parents[1]


def card(sku):
    return f"""<li class="lv-product-card"><a class="lv-product-card__url"
      href="/kor-kr/products/test/{sku}"><h2 class="lv-product-card__name">{sku} 상품</h2></a>
      <span class="lv-product-card__price">₩1,230,000</span></li>"""


def page(url, sku):
    return (f'<link rel="canonical" href="{url}"><ul>{card(sku)}</ul>'
            f'<aside class="recommendations">{card("M99999")}</aside>')


class ListingDriver:
    def __init__(self, pages):
        self.pages = pages
        self.visits = []

    def get(self, url):
        self.visits.append(url)
        self.current_url = url
        self.page_source = self.pages[url]

    def find_element(self, *args):
        return True

    def find_elements(self, *args):
        return [True]


class LvInventoryFlowTest(unittest.TestCase):
    def setUp(self):
        self.config = load_brand_config(ROOT / "config/lv.json", ROOT)
        self.urls = self.config["categories"]
        self.names = list(self.urls)
        self.skus = {name: f"M2A{i:03d}" for i, name in enumerate(self.names)}
        self.pages = {url: page(url, self.skus[name]) for name, url in self.urls.items()}

    def test_configured_categories_from_listing_to_selected_inventory_rows(self):
        with TemporaryDirectory() as tmp:
            self.config["project_root"] = tmp
            self.config["scraping_settings"].update(fetch_detail=False, inter_category_delay_sec=0)
            store = ExcelProductStore(Path(tmp) / "LV.xlsx")
            driver = ListingDriver(self.pages)
            runner = CrawlRunner(CheckpointStore(Path(tmp) / "ck"),
                                 driver_context_factory=lambda *_: nullcontext(driver))
            with (patch("scrapers.base_scraper.time.sleep"), patch.object(LvScraper, "_dismiss_known_popups"),
                  patch.object(LvScraper, "_scroll_for_lazy_content", return_value={"placeholder_count": 0})):
                for names in (self.names[::2], self.names[1::2]):
                    with self.subTest(names=names):
                        driver.visits.clear()
                        summary = runner.run(CrawlRequest("lv", "Louis Vuitton", "lv", self.config, names), store)
                        self.assertEqual(driver.visits, [self.urls[n] for n in names])
                        self.assertEqual(summary.success_count, len(names))
                        for cat in summary.categories:
                            self.assertEqual(cat.collected_references, [self.skus[cat.category]])
                            rows = store.load_category(cat.category)
                            self.assertEqual([(r.category, r.reference, r.price) for r in rows],
                                             [(cat.category, self.skus[cat.category], 1230000)])
            selected = ["Bag(Woman)", "Wallet(Man)"]
            stale = {"name": "이전 실행", "category": selected[0], "reference": "M10000",
                     "url": "https://kr.louisvuitton.com/kor-kr/products/old/M10000", "price": 100}
            store.save_category(selected[0], [stale])
            batch = {name: {self.skus[name]} for name in selected}
            tasks = load_inventory_tasks(store.file_path, selected, "lv", batch)
            self.assertEqual([(t["category"], t["reference"]) for t in tasks], [(n, self.skus[n]) for n in selected])
            survey = load_workbook(BytesIO(lv_inventory_checklist(tasks)))
            try:
                self.assertEqual(survey.sheetnames, selected)
                for name in selected:
                    self.assertEqual(survey[name]["A2"].value, self.skus[name])
                    self.assertEqual(survey[name]["E2"].value, "미조회")
                    self.assertTrue(survey[name]["C2"].hyperlink.target.endswith("/" + self.skus[name]))
            finally:
                survey.close()

    def test_saved_category_matching_rejects_misfiled_pages_and_merges_duplicates(self):
        sources = [(f"{i}.html", self.pages[self.urls[name]].encode()) for i, name in enumerate(self.names)]
        rows = read_selected_catalogs(sources + [sources[0]], self.names, self.config)
        self.assertEqual({n: [r["reference"] for r in rows[n]] for n in self.names},
                         {n: [self.skus[n]] for n in self.names})
        with self.assertRaisesRegex(ValueError, "일치하지"):
            read_selected_catalogs([sources[1]], [self.names[0]], self.config)
        driver = ListingDriver(self.pages)
        driver.get(self.urls[self.names[1]])
        with self.assertRaisesRegex(ValueError, "카테고리가 다릅니다"):
            LvScraper(driver, self.config)._extract_loaded_category(driver.page_source, self.names[0], self.urls[self.names[0]])

    def test_initial_and_rendered_items_combine_without_unrelated_products(self):
        name = self.names[0]
        url = self.urls[name]
        def item(sku):
            return {"name": sku, "sku": sku, "url": f"/kor-kr/products/test/{sku}"}
        payload = {"props": {"pageProps": {"category": {"products": [item("M2A101"), item("M2A102")]}},
                             "apolloState": {"Product:M99999": item("M99999")}}}
        html = (f'<script id="__NEXT_DATA__">{json.dumps(payload)}</script>'
                + card("M2A102") + card("1AF123") + f'<nav>{card("M99999")}</nav>')
        parser = LvScraper(None, self.config)
        rows = parser.extract_products_from_html(html, name, url)
        self.assertEqual([r["reference"] for r in rows], ["M2A101", "M2A102", "1AF123"])
        payload["props"]["pageProps"] = {}
        html = f'<script id="__NEXT_DATA__">{json.dumps(payload)}</script>' + card("1AF123")
        self.assertEqual([r["reference"] for r in parser.extract_products_from_html(html, name, url)], ["1AF123"])

    def test_first_use_screen_import_preview_and_manual_checklist(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / "Louis Vuitton.xlsx"
            with (patch("main.get_excel_output_path", side_effect=lambda name: folder / (name + ".xlsx")),
                  patch("main.CHECKPOINT_ROOT", folder / "ck")):
                app = AppTest.from_string("from main import main\nmain()", default_timeout=15).run()
                app.selectbox[0].set_value("lv").run()
                selected = ["Bag(Woman)", "Wallet(Man)"]
                app.multiselect(key="crawl_categories_lv").set_value(selected).run()
                inputs = [(f"{i}.html", self.pages[self.urls[name]].encode(), "text/html")
                          for i, name in enumerate(selected)]
                app.file_uploader(key="lv_saved_catalogs").set_value(inputs).run()
                next(b for b in app.button if b.label == "상품 Excel에 반영").click().run()
                self.assertFalse(app.exception)
                self.assertTrue(path.exists())
                app.sidebar.radio[0].set_value("매장 재고 확인").run()
                self.assertEqual(app.selectbox(key="inventory_brand").value, "lv")
                sheets = app.multiselect(key="inventory_sheets_lv_batch")
                self.assertEqual(sheets.options, selected)
                sheets.set_value([selected[1]]).run()
                next(b for b in app.button if b.label == "조회 대상 미리보기").click().run()
                self.assertFalse(app.exception)
                self.assertEqual(list(app.dataframe[0].value["품번"]), [self.skus[selected[1]]])
                self.assertNotIn("재고 확인 시작", [button.label for button in app.button])
                self.assertIn("수동 재고 조사표 다운로드", [button.label for button in app.get("download_button")])
                self.assertFalse(path.with_stem(path.stem + "_stock").exists())

    def test_lv_has_no_automatic_stock_provider(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "LV.xlsx"
            name = self.names[0]
            store = ExcelProductStore(path)
            store.save_category(name, LvScraper(None, self.config).extract_products_from_html(
                self.pages[self.urls[name]], name, self.urls[name]))
            with patch("utils.dior_stock_api.fetch_stores_with_stock_via_driver") as fetch:
                result = InventoryRunner().run(InventoryRequest("lv", self.config, path, [name]))
            self.assertIn("지원하지 않는", result.fatal_error)
            self.assertEqual(result.persisted_count, 0)
            self.assertFalse(result.output_path.exists())
            fetch.assert_not_called()
