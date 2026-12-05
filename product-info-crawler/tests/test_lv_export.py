from email.message import EmailMessage
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from openpyxl import load_workbook

from lv_export.catalog import AccessDenied, HANDBAGS, PageError, merge, page_products
from lv_export.files import checked_url, read_page_file, read_url, write_excel


URL = "https://kr.louisvuitton.com/kor-kr/products/example-nvprod1234v/M2A099"
LISTING = f"""<meta charset="utf-8"><ul><li class="lv-product-card">
<a href="{URL}"><h2>테스트 가방</h2><span class="lv-product-card__price">₩3,200,000</span></a>
</li></ul>"""
DETAIL = f"""<link rel="canonical" href="{URL}"><h1>테스트 가방</h1>
<script type="application/ld+json">{{"@graph":[
{{"@type":"Product","name":"테스트 가방","sku":"M2A099","description":"상세 설명","color":"블랙","material":"가죽","size":"20 cm"}},
{{"@type":"Product","name":"추천 상품","url":"/kor-kr/products/other/M12345","sku":"M12345"}}]}}</script>"""


class ExportTest(unittest.TestCase):
    def test_saved_pages_merge_into_real_excel(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            listing = folder / "여성 가방.html"
            listing.write_text(LISTING, encoding="utf-8")
            archive = EmailMessage()
            archive["Snapshot-Content-Location"] = URL
            archive.make_related()
            page = EmailMessage()
            page.set_content(DETAIL, subtype="html", charset="utf-8", cte="quoted-printable")
            archive.attach(page)
            mhtml = folder / "상세.mhtml"
            mhtml.write_bytes(archive.as_bytes())
            rows = merge(read_page_file(listing) + read_page_file(mhtml))
            self.assertEqual(len(rows), 1)
            output = folder / "결과.xlsx"
            write_excel(output, rows)
            wb = load_workbook(output)
            try:
                self.assertEqual([cell.value for cell in wb.active[2]],
                                 ["테스트 가방", "M2A099", 3200000, "블랙", "가죽", "20 cm", "상세 설명", URL])
                self.assertEqual(wb.active["C2"].data_type, "n")
                self.assertEqual(wb.active["H2"].hyperlink.target, URL)
            finally:
                wb.close()

    def test_visible_card_merges_with_initial_listing_data(self):
        html = LISTING + """
        <script id="__NEXT_DATA__">{"props":{"pageProps":{"category":{"products":[{
        "name":"테스트 가방","sku":"M2A099","url":"/kor-kr/products/example-nvprod1234v/M2A099",
        "color":"블랙"}]}}}}</script>"""
        rows = page_products(html, HANDBAGS)
        self.assertEqual([(row.sku, row.color, row.price) for row in rows], [("M2A099", "블랙", 3200000)])

    def test_access_denied_and_empty_result_do_not_create_a_workbook(self):
        with TemporaryDirectory() as tmp:
            output = Path(tmp) / "existing.xlsx"
            output.write_bytes(b"previous")
            with self.assertRaises(AccessDenied):
                page_products("<html><title>Access Denied</title></html>")
            with self.assertRaises(PageError):
                page_products("<html><h1>Louis Vuitton</h1></html>")
            with self.assertRaises(PageError):
                write_excel(output, [])
            self.assertEqual(output.read_bytes(), b"previous")

    def test_url_read_uses_final_url_and_stops_on_403(self):
        with patch("lv_export.files.build_opener") as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value = LISTING.encode()
            response.geturl.return_value = HANDBAGS
            self.assertEqual(read_url(HANDBAGS)[0].sku, "M2A099")
            opener.return_value.open.side_effect = HTTPError(HANDBAGS, 403, "Forbidden", {}, None)
            with self.assertRaisesRegex(AccessDenied, "403"):
                read_url(HANDBAGS)
            self.assertEqual(opener.return_value.open.call_count, 2)
        with self.assertRaises(PageError):
            checked_url("https://example.com/kor-kr/products/example/M2A099")

    def test_text_from_source_is_written_as_excel_text(self):
        rows = page_products(LISTING.replace("테스트 가방", "=1+1"))
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "text.xlsx"
            write_excel(path, rows)
            wb = load_workbook(path)
            try:
                self.assertEqual(wb.active["A2"].data_type, "s")
                self.assertEqual(wb.active["A2"].value, "=1+1")
            finally:
                wb.close()
