import re

from bs4 import BeautifulSoup

from .base_scraper import BaseScraper


class CartierScraper(BaseScraper):
    BASE_URL = "https://www.cartier.com"

    # 스펙 불릿을 소재 라인과 치수 라인으로 가르는 기준.
    # "750/1000 옐로우 골드" → 소재 / "체인 길이: 20cm" → 사이즈
    _DIMENSION_RE = re.compile(r"\d\s*(mm|cm)\b", re.I)

    # ── 상세 페이지 ────────────────────────────────────────────────────────────
    # JSON-LD Product가 있긴 하지만 name/sku/image/description뿐이고, 그 description마저
    # 금속 문자열("화이트 골드, 옐로우 골드, 핑크 골드")이라 설명 칼럼에 들어가면 안 된다.
    # color/material/size 키는 아예 없다. 이미지·sku만 JSON-LD에서 받고 나머지는 PDP DOM에서 만든다.

    def _parse_detail_from_next_data(self, html: str) -> dict:
        result = self._parse_detail_from_json_ld(html)
        result.pop("description", None)

        soup = BeautifulSoup(html, "html.parser")

        story = self._extract_story(soup)
        if story:
            result["description"] = story

        bullets = [
            li.get_text(" ", strip=True)
            for li in soup.select(".pdp-main__description-full .format-bullet li")
        ]
        bullets = [b for b in bullets if b]

        material = [b for b in bullets if not self._DIMENSION_RE.search(b)]
        if material:
            result["material"] = "\n".join(dict.fromkeys(material))

        # 링은 사이즈 셀렉터(호수)가, 브레이슬릿·체인은 스펙의 길이 라인이 사이즈가 된다
        sizes = self._extract_size_options(soup) or [b for b in bullets if self._DIMENSION_RE.search(b)]
        if sizes:
            result["sizes"] = ", ".join(dict.fromkeys(sizes))

        return result

    @staticmethod
    def _extract_story(soup) -> str:
        """설명 블록의 첫 서술 span. 스펙 불릿·법적 고지 span은 건너뛴다."""
        block = soup.select_one(".pdp-main__description-full")
        if not block:
            return ""
        for span in block.find_all("span", recursive=False):
            if span.select_one(".format-bullet, .pdp__product-spec"):
                continue
            text = span.get_text(" ", strip=True)
            if text:
                return text
        return ""

    @classmethod
    def _extract_size_options(cls, soup) -> list[str]:
        """호수 옵션. 플레이스홀더('선택')는 data-attr-value가 없어 자연히 걸러진다."""
        sizes = []
        for option in soup.select(".pdp-main__section--attributes option[data-attr-value]"):
            # 품절 옵션은 "44 mm - 재입고알림 신청하기" 형태
            label = option.get_text(" ", strip=True).split("-")[0].strip()
            if label:
                sizes.append(label)
        return sizes
