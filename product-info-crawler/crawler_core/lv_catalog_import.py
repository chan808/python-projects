from collections import defaultdict
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from lv_export.catalog import PageError
from lv_export.files import decode_saved_page
from scrapers.lv_scraper import LvScraper
from utils.lv_catalog import category_id


def read_selected_catalogs(files, selected_categories, config):
    """Group saved official listing pages by their embedded category ID."""
    names = {}
    configured_urls = config["categories"]
    parser = LvScraper(None, config)
    for name in selected_categories:
        key = category_id(configured_urls.get(name, ""))
        if not key or key in names:
            raise PageError(f"설정에서 카테고리 주소를 구분할 수 없습니다. {name}")
        names[key] = name
    grouped = defaultdict(list)
    for filename, data in files:
        html, origin = decode_saved_page(filename, data)
        soup = BeautifulSoup(html, "html.parser")
        canonical = soup.select_one("link[rel~=canonical][href]")
        declared = urljoin(origin, canonical["href"]) if canonical else ""
        url = origin or declared
        key = category_id(url)
        if not key or key not in names or (declared and category_id(declared) != key):
            raise PageError(f"{filename}의 원본 주소가 선택한 LV 카테고리와 일치하지 않습니다.")
        name = names[key]
        rows = parser.extract_products_from_html(str(soup), name, url)
        if not rows:
            raise PageError(f"{filename}에서 목록 상품을 찾지 못했습니다.")
        grouped[name].extend(rows)
    return {name: parser._deduplicate_by_url(grouped[name]) for name in selected_categories if name in grouped}
