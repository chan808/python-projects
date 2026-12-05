import os
import re
import tempfile
from email import policy
from email.parser import BytesParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, build_opener

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from lv_export.catalog import AccessDenied, PageError, page_products, store_url


def checked_url(value):
    value = value.strip()
    if not value.lower().startswith("https://") or not store_url(value):
        raise PageError("루이비통 한국 공식 사이트의 https://kr.louisvuitton.com/kor-kr/ 주소를 입력해 주세요.")
    parts = urlsplit(store_url(value))
    return urlunsplit((parts.scheme, parts.netloc, quote(parts.path, safe="/%:@!$&'()*+,;=-._~"),
                       quote(parts.query, safe="=&%:+,/?@"), ""))


class StoreRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, checked_url(newurl))


def read_url(value):
    try:
        with build_opener(StoreRedirect()).open(checked_url(value), timeout=15) as response:
            html = response.read(16 * 1024 * 1024 + 1)
            if len(html) > 16 * 1024 * 1024:
                raise PageError("웹페이지가 너무 큽니다. 브라우저에 저장한 페이지 파일을 선택해 주세요.")
            return page_products(html, response.geturl())
    except HTTPError as exc:
        if exc.code in (401, 403, 429):
            raise AccessDenied(f"사이트에서 요청을 제한했습니다 (HTTP {exc.code}). 상품이 보이는 브라우저 페이지를 저장해 불러오세요.") from exc
        raise PageError(f"사이트에서 페이지를 열지 못했습니다 (HTTP {exc.code}).") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise PageError("웹페이지에 연결할 수 없습니다. 인터넷 연결 또는 주소를 확인해 주세요.") from exc


def read_page_file(path):
    path = Path(path)
    if path.stat().st_size > 150 * 1024 * 1024:
        raise PageError("150MB를 넘는 페이지입니다. ‘웹페이지, HTML만’ 형식으로 다시 저장해 주세요.")
    html, origin = decode_saved_page(path.name, path.read_bytes())
    return page_products(html, origin)


def decode_saved_page(name, data):
    if len(data) > 150 * 1024 * 1024:
        raise PageError("페이지 파일은 최대 150MB까지 읽을 수 있습니다.")
    origin = ""
    if Path(name).suffix.lower() in {".mhtml", ".mht"}:
        archive = BytesParser(policy=policy.default).parsebytes(data)
        start = archive.get_param("start")
        parts = [p for p in archive.walk() if p.get_content_type() == "text/html"]
        part = next((p for p in parts if start and p.get("Content-ID") == start), None)
        part = part or next(iter(parts), None)
        if part is None:
            raise PageError("저장한 페이지 파일 안에 HTML 본문이 없습니다.")
        origin = str(archive.get("Snapshot-Content-Location") or part.get("Content-Location") or "")
        data = part.get_payload(decode=True) or b""
    if not origin:
        saved = re.search(br"saved from url=\(\d+\)(https://[^\s<>]+)", data[:4096], re.I)
        if saved:
            origin = saved.group(1).decode("utf-8", "replace")
    # Browser archives commonly contain UTF-8 without an HTML charset declaration.
    try:
        html = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        html = data
    return html, origin


COLUMNS = (("상품명", "name", 38), ("품번", "sku", 16), ("가격(원)", "price", 18),
           ("색상", "color", 20), ("소재", "material", 30), ("사이즈", "size", 24),
           ("설명", "description", 68), ("상품 링크", "url", 58))


def write_excel(path, products):
    if not products:
        raise PageError("저장할 상품이 없습니다.")
    path = Path(path)
    book = Workbook()
    sheet = book.active
    sheet.title = "루이비통 상품"
    sheet.freeze_panes = "C2"
    sheet.append([label for label, _, _ in COLUMNS])
    for index, (_, _, width) in enumerate(COLUMNS, 1):
        header = sheet.cell(1, index)
        header.font = Font(color="FFFFFF", bold=True)
        header.fill = PatternFill("solid", fgColor="305A52")
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.row_dimensions[1].height = 23
    for index, row in enumerate(products, 2):
        for column, (_, key, _) in enumerate(COLUMNS, 1):
            value = getattr(row, key)
            cell = sheet.cell(index, column)
            if isinstance(value, str):
                cell.value = ILLEGAL_CHARACTERS_RE.sub("", value)[:32767]
                cell.data_type = "s"
            else:
                cell.value = value
            if key == "price":
                cell.number_format = "#,##0"
            elif key == "url":
                cell.hyperlink = value
                cell.style = "Hyperlink"
            cell.alignment = Alignment(vertical="top")
    sheet.auto_filter.ref = sheet.dimensions
    fd, temp = tempfile.mkstemp(dir=path.parent, suffix=".xlsx")
    os.close(fd)
    try:
        book.save(temp)
        os.replace(temp, path)
    finally:
        book.close()
        Path(temp).unlink(missing_ok=True)
