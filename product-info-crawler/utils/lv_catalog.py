import re
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit


def official_store_url(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    return url if parts.scheme == "https" and parts.netloc == "kr.louisvuitton.com" else ""


def product_reference(url: str) -> str:
    parts = urlsplit(official_store_url(url))
    if "/products/" not in parts.path:
        return ""
    last = unquote(parts.path).rstrip("/").rsplit("/", 1)[-1].split("-")[-1]
    if re.fullmatch(r"[A-Z0-9]{6,10}", last) and any(c.isalpha() for c in last) and any(c.isdigit() for c in last):
        return last
    return ""


def category_id(url: str) -> str:
    parts = urlsplit(official_store_url(url))
    if not parts.path.startswith("/kor-kr/"):
        return ""
    path = unquote(parts.path).rstrip("/")
    if "/products/" in path or path in {"/kor-kr", "/kor-kr/homepage"}:
        return ""
    match = re.search(r"/_/(N-[a-zA-Z0-9]+)$", path)
    key = match.group(1) if match else path
    query = sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                   if not k.startswith("utm_") and k != "gclid")
    return key + ("?" + urlencode(query) if query else "")
