import json
import re
from dataclasses import dataclass, fields
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from utils.helper import parse_price_value


STORE = "https://kr.louisvuitton.com"
HANDBAGS = STORE + "/kor-kr/women/handbags/_/N-tfr7qdp"
SKU = re.compile(r"(?=[A-Z0-9]*[A-Z])(?=[A-Z0-9]*[0-9])[A-Z0-9]{6,10}")
WON = re.compile(r"(?:₩|KRW)\s*[\d][\d,.]*|[\d][\d,.]*\s*원", re.I)


class PageError(ValueError):
    pass


class AccessDenied(PageError):
    pass


def store_url(raw, base=STORE):
    if not isinstance(raw, str) or not raw.strip():
        return ""
    try:
        u = urlsplit(urljoin(base, raw.strip()))
        if (u.scheme != "https" or u.hostname != "kr.louisvuitton.com" or
                u.username is not None or u.password is not None or u.port not in (None, 443)
                or not u.path.startswith("/kor-kr/")):
            return ""
    except ValueError:
        return ""
    return urlunsplit(("https", "kr.louisvuitton.com", u.path, u.query, ""))


def product_url(raw, base=STORE):
    url = store_url(raw, base)
    return url if "/products/" in urlsplit(url).path else ""


def url_sku(url):
    last = unquote(urlsplit(url).path).rstrip("/").split("/")[-1].split("-")[-1]
    return last if SKU.fullmatch(last) else ""


def plain(value):
    if isinstance(value, dict):
        return plain(value.get("name") or value.get("value") or value.get("label"))
    if isinstance(value, list):
        return ", ".join(filter(None, map(plain, value)))
    return " ".join(str(value).split()) if isinstance(value, (str, int, float)) else ""


def visible(node, selector):
    element = node.select_one(selector)
    if element is None:
        return ""
    return plain(element.get("content") or element.get_text(" ", strip=True))


@dataclass
class Product:
    name: str
    sku: str
    url: str
    price: int | None = None
    color: str = ""
    material: str = ""
    size: str = ""
    description: str = ""


def merge(rows):
    """Keep first-seen order and fill gaps between listing and detail pages."""
    combined = []
    by_sku, by_url = {}, {}
    for row in rows:
        key = row.url.partition("?")[0].rstrip("/")
        existing = by_sku.get(row.sku) if row.sku else None
        if existing is None:
            candidate = by_url.get(key)
            if candidate and (not row.sku or not candidate.sku or row.sku == candidate.sku):
                existing = candidate
        if existing is None:
            existing = row
            combined.append(row)
        else:
            for field in fields(Product):
                if getattr(existing, field.name) in ("", None):
                    setattr(existing, field.name, getattr(row, field.name))
        if existing.sku:
            by_sku[existing.sku] = existing
        by_url[key] = existing
    return combined


def json_products(node):
    if isinstance(node, list):
        for entry in node:
            yield from json_products(entry)
    if not isinstance(node, dict):
        return
    types = node.get("@type", [])
    if isinstance(types, str):
        types = [types]
    if any(str(t).rsplit("/", 1)[-1] == "Product" for t in types or []):
        yield node
        return
    for key in ("@graph", "itemListElement", "item", "mainEntity", "hasVariant"):
        yield from json_products(node.get(key))


def from_schema(item, base):
    offers = item.get("offers") or {}
    if isinstance(offers, list):
        offers = next((v for v in offers if isinstance(v, dict)), {})
    if not isinstance(offers, dict):
        offers = {}
    raw_url = item.get("url") or offers.get("url") or item.get("@id") or base
    url = product_url(raw_url, base)
    name = plain(item.get("name"))
    if not url or not name:
        return None
    price = None
    if offers.get("priceCurrency") in (None, "", "KRW"):
        price = parse_price_value(offers.get("price"))
    return Product(name, plain(item.get("sku")) or url_sku(url), url, price,
                   plain(item.get("color")), plain(item.get("material")),
                   plain(item.get("size")), plain(item.get("description")))


def card_products(soup, base):
    for link in soup.select('a[href*="/products/"]'):
        url = product_url(link.get("href"), base)
        if not url:
            continue
        card = link.find_parent(class_="lv-product-card") or link.find_parent("li") or link
        name = visible(card, ".lv-product-card__name, [itemprop=name], h2, h3")
        if not name:
            image = link.select_one("img[alt]")
            name = link.get("aria-label") or link.get("title") or link.get_text(" ", strip=True)
            if not name and image:
                name = image["alt"]
        name = WON.sub("", plain(name)).strip(" |–-")
        if not name:
            continue
        raw_price = visible(card, ".lv-product-card__price, [itemprop=price]")
        if not raw_price:
            amount = WON.search(card.get_text(" ", strip=True))
            raw_price = amount.group() if amount else ""
        sku = plain(card.get("data-sku") or link.get("data-sku")) or url_sku(url)
        yield Product(name, sku, url, parse_price_value(raw_price))


def listing_data(soup, base):
    tag = soup.select_one("script#__NEXT_DATA__")
    if not tag:
        return
    try:
        data = json.loads(tag.string or "")
    except (ValueError, TypeError):
        return
    if not isinstance(data, dict):
        return
    props = data.get("props") or {}
    if not isinstance(props, dict):
        return
    page = props.get("pageProps") or {}
    if not isinstance(page, dict):
        return
    sections = [page, page.get("category"), page.get("searchResult"), page.get("plpData")]
    if isinstance(page.get("queries"), list):
        sections.extend(page["queries"])
    for section in sections:
        if not isinstance(section, dict):
            continue
        items = section.get("products") or section.get("hits") or []
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            attrs = item.get("attributes")
            entry = {**attrs, **item} if isinstance(attrs, dict) else item
            link = entry.get("productLink") or {}
            url = product_url(entry.get("url") or entry.get("slug") or
                              (link.get("uri") if isinstance(link, dict) else ""), base)
            name = plain(entry.get("name") or entry.get("title") or entry.get("titleInt"))
            if not (url and name):
                continue
            price = entry.get("price")
            if isinstance(price, list):
                price = next(iter(price), None)
            if isinstance(price, dict):
                price = price.get("value") or price.get("amount") or price.get("price")
            sku = plain(entry.get("sku") or entry.get("identifier")) or url_sku(url)
            yield Product(name, sku, url, parse_price_value(price), plain(entry.get("color")),
                          plain(entry.get("material") or entry.get("variantName")))


def page_products(html, origin=""):
    soup = BeautifulSoup(html, "html.parser")
    title = visible(soup, "title").lower()
    text = soup.get_text(" ", strip=True).lower()
    if (title in {"access denied", "403 forbidden", "just a moment..."}
            or ("access denied" in text[:600] and not soup.select_one("h1.lv-product__title"))
            or ("page unavailable" in text[:600] and "reference id" in text[:1200])):
        raise AccessDenied("사이트의 접근 거부 화면입니다. 상품이 표시된 페이지가 필요합니다.")
    canonical = soup.select_one('link[rel~=canonical][href]')
    og_url = visible(soup, 'meta[property="og:url"]')
    base = store_url(canonical.get("href"), origin or STORE) if canonical else ""
    base = base or store_url(og_url, origin or STORE) or store_url(origin) or STORE
    source_product = product_url(origin)
    if source_product and url_sku(source_product) and not url_sku(base):
        base = source_product
    page_product = product_url(base)
    rows = []
    for tag in soup.select('script[type="application/ld+json"]'):
        try:
            payload = json.loads(tag.string or tag.get_text())
        except (ValueError, TypeError):
            continue
        for item in json_products(payload):
            row = from_schema(item, base)
            if row:
                rows.append(row)
    if page_product:
        # A detail page can also contain recommendation cards. Export the current product only.
        sku = url_sku(page_product)
        path = urlsplit(page_product).path.rstrip("/")
        rows = [row for row in rows if (sku == row.sku if sku and row.sku
                else urlsplit(row.url).path.rstrip("/") == path)]
        name = visible(soup, "h1") or visible(soup, 'meta[property="og:title"]')
        price = visible(soup, '[itemprop="price"], .lv-product__price, .lv-price, meta[property="product:price:amount"]')
        evidence = price or visible(soup, ".lv-product__description, .lv-product-dimension")
        if rows or (name and (evidence or "product" in visible(soup, 'meta[property="og:type"]').lower())):
            rows.append(Product(name or rows[0].name, sku, page_product,
                                parse_price_value(price),
                                visible(soup, '[itemprop="color"]'),
                                visible(soup, '[itemprop="material"]'),
                                visible(soup, '.lv-product-dimension, [itemprop="size"]'),
                                visible(soup, '.lv-product__description, [itemprop="description"], meta[property="og:description"]')))
    else:
        rows.extend(listing_data(soup, base))
        rows.extend(card_products(soup, base))
    if not rows:
        raise PageError("이 페이지에서 상품을 찾지 못했습니다. 상품명과 가격이 보이는 목록이나 상세 페이지를 저장해 주세요.")
    return merge(rows)
