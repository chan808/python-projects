# 새 브랜드 추가 방법

대부분의 브랜드는 **config 하나로 시작할 수 있다.** 공통 카드 목록 파싱, SKU 추출, JSON-LD 상세 파싱이 `BaseScraper`에 있고, 전용 scraper 모듈이 없을 때 registry가 자동으로 공통 구현을 사용한다.

## 1. config 만들기

`config/_template.json`을 `config/{brand_id}.json`으로 복사하고 값을 채운다. `_`로 시작하는 JSON은 브랜드 자동 탐색에서 제외되므로 템플릿 자체는 화면에 나타나지 않는다.

다음 이름을 같게 맞추면 찾기 쉽고 registry 규칙도 단순해진다.

```json
{
  "brand": {
    "id": "example_brand",
    "display_name": "Example Brand",
    "scraper": "example_brand"
  }
}
```

`brand.id`와 `brand.scraper`는 영문 소문자로 시작하고 소문자·숫자·밑줄만 사용한다. Python 예약어는 사용할 수 없다. `display_name`은 화면과 Excel 파일명에 표시되는 사용자용 이름이다.

Google Sheets를 쓰지 않는 브랜드라면 `google_sheets` 섹션은 생략할 수 있다. Excel 실행 시 Google 자격 증명을 요구하지 않는다.

전체 키와 타입은 [config-guide.md](config-guide.md)를 참고한다.

### 목록 selectors

다음 네 값은 비어 있지 않은 CSS 셀렉터여야 한다.

- `product_card`: 상품 하나를 감싸는 반복 요소
- `name`: 카드 안의 상품명
- `price`: 카드 안의 가격
- `link`: 카드 안의 상세 링크

`colors`와 `lazy_placeholder`는 선택 사항이다. 이 구조만으로 카드가 파싱된다면 scraper Python 파일을 만들지 않는다.

### reference(SKU) 규칙

속성에서 읽는 경우:

```json
"reference": {
  "source": "attr",
  "attrs": ["data-pid", "data-sku"]
}
```

정규식으로 읽는 경우:

```json
"reference": {
  "source": "regex",
  "target": "url",
  "pattern": "-p-([A-Z0-9]+)$"
}
```

- `attr`: 카드와 링크에서 `attrs` 순서대로 찾는다.
- `regex`: `target`을 `url`, `card`, `any` 중 하나로 지정한다.
- 정규식에 캡처 그룹이 있으면 1번 그룹, 없으면 전체 매칭을 반환한다.
- 규칙을 생략하면 상세 JSON-LD의 `sku` 또는 `mpn`으로 채울 수 있지만, 목록 단계 품질 검증을 안정적으로 통과하려면 목록에서 reference 또는 URL을 확보하는 편이 좋다.

### 상세 selectors

공통 상세 파서는 `__NEXT_DATA__`, JSON-LD를 먼저 읽고 비어 있는 필드만 `detail_selectors`로 보완한다. 모든 상세 셀렉터는 선택 사항이다.

- `description`, `colors`, `material`: 매칭된 텍스트를 중복 제거하고 줄바꿈으로 연결
- `sizes`: 중복 제거 후 쉼표로 연결
- `images`: `src`/`data-src` URL을 중복 제거해 이미지 처리 입력으로 사용

## 2. config-only로 먼저 검증하기

`scrapers/example_brand_scraper.py`가 없으면 `get_scraper_class("example_brand")`는 요청한 모듈 자체가 없을 때에만 `BaseScraper`를 반환한다. 따라서 중앙 registry 표를 수정할 필요가 없다.

다음 구조라면 config-only로 충분하다.

- 목록이 반복 카드이고 CSS 셀렉터로 이름·가격·링크를 잡을 수 있음
- 상세 페이지에 `application/ld+json`의 `@type: Product`가 있음
- 무한스크롤과 팝업 처리가 공통 동작으로 충분함

앱을 다시 실행하면 정상 config가 자동으로 브랜드 선택 목록에 나타난다. 한 config가 잘못되어도 다른 브랜드는 계속 나타나며, 잘못된 파일은 화면의 `설정 오류`에 격리된다.

주의: 전용 모듈 파일은 존재하지만 그 안에서 dependency import가 실패한 경우 registry가 `BaseScraper`로 숨기지 않는다. 이는 고쳐야 할 코드 결함이다.

## 3. 전용 scraper가 필요한 경우

다음 상황에서는 `scrapers/{scraper_key}_scraper.py`를 만들고 `BaseScraper`를 상속한다.

- 목록이 일반 카드 반복 구조가 아님
- 페이지네이션/API 응답을 따로 순회해야 함
- SPA 렌더 완료 조건이 브랜드별로 다름
- `__NEXT_DATA__`나 자체 JSON 구조를 해석해야 함
- DOM 필드 사이에 조건부 의미가 있어 config 셀렉터만으로 부족함
- 상세 또는 재고 외부 API 호출이 필요함

네이밍 규칙은 `{scraper_key}_scraper.py` → 스네이크케이스를 파스칼케이스로 바꾼 `{ScraperKey}Scraper`다.

```python
from .base_scraper import BaseScraper


class ExampleBrandScraper(BaseScraper):
    BASE_URL = "https://www.example.com"

    def extract_products_from_html(self, html, category_name, category_url):
        products = super().extract_products_from_html(
            html, category_name, category_url
        )
        # 공통 결과에 브랜드 고유 보정만 추가한다.
        return products
```

기존 코드에서는 `scrapers/bottega_scraper.py`가 작은 보정 구현, `scrapers/lv_scraper.py`와 `scrapers/gucci_scraper.py`가 특수 플로우 예시다.

### 상세 데이터 소스 파악 순서

1. 상세 HTML의 `application/ld+json`에서 `@type: Product`를 찾는다. 값이 충분하면 코드 작성이 필요 없다.
2. `<script id="__NEXT_DATA__">` 또는 `window.__NUXT__` 같은 SSR payload를 찾는다.
3. 브라우저 Network에서 상품 상세 API가 있는지 확인한다.
4. 구조화 데이터가 부족하면 `detail_selectors`를 채운다.
5. 조건 분기나 병합이 필요할 때만 메서드를 오버라이드한다.

### 주요 오버라이드 포인트

| 메서드 | 사용할 때 |
|---|---|
| `extract_products_from_html()` | 목록 카드 구조가 특수하거나 여러 소스를 병합할 때 |
| `parse_category()` | Gucci처럼 페이지네이션 등 전체 목록 흐름이 다를 때 |
| `_before_navigate()` | 페이지 이동 전 쿠키·상태 처리가 필요할 때 |
| `_wait_for_content()` | `<body>`보다 정확한 목록 렌더 조건이 필요할 때 |
| `_parse_detail_from_next_data()` | 브랜드 고유 SSR JSON을 해석할 때 |
| `_fill_from_selectors()` | 필드 의미가 단순 CSS 매핑으로 표현되지 않을 때 |
| `_wait_for_detail_content()` | 상세 SPA 완료를 명시적으로 기다릴 때 |
| `_detail_wait_range()` | 상세 페이지 사이 settle 시간을 조절할 때 |
| `parse_detail()` | 공통 상세 결과 뒤에 구조화 API 등을 추가할 때 |

재고 지원 브랜드를 추가하는 작업은 scraper 추가와 별개다. `crawler_core.capabilities.InventoryProvider`와 재시도·오류 의미를 정의하고 재고 runner 테스트를 추가해야 한다.

## 4. 실제로 자주 생기는 함정

### 태그명을 과하게 고정하지 않기

`h2.c-product__name`은 실제 요소가 `div`로 바뀌면 0개가 된다. `.c-product__name`, `.l-pdp__colorname`처럼 안정적인 클래스만으로 충분한지 먼저 확인한다.

Bottega는 `div.l-productgrid__item`이 사라지고 `div.c-product__wrapper`로 바뀐 적이 있다. 목록 셀렉터는 추측하지 말고 실제 페이지에서 확인한다.

### 목록 SKU와 상세 SKU가 다를 수 있음

Bottega의 목록 `data-pid`는 `766014VCPP11139`, 상세 JSON-LD `sku`는 `813122207`로 달랐다. 이미지 파일과 사용자 상품 구분이 목록 SKU를 기준으로 한다면 목록 reference를 유지해야 한다. 상세 enrichment는 기존 목록 reference를 우선하므로 목록 추출이 중요하다.

### 가격의 machine-readable 값 우선

`<p content="7100000">₩ 7,100,000</p>` 같은 마크업은 화면 텍스트보다 `content`가 안정적이다. 공통 `parse_price()`가 이를 우선하므로 별도 문자열 가공을 중복 작성하지 않는다.

### 무한스크롤 미완료를 성공으로 취급하지 않기

실제 사이트에서 `max_scroll_loops`와 `max_scroll_seconds`가 충분한지 확인한다. 상한으로 중단되면 안전 업데이트는 기존 누락 행을 보존하지만 완전 교체는 기본 차단된다. 테스트 편의를 위해 위험 override를 기본값으로 만들지 않는다.

### 시트명 충돌

Excel은 금지 문자 치환과 31자 제한을 적용한다. 서로 다른 두 카테고리가 정리 후 같은 이름이 되면 config 전체가 거부된다. 카테고리 이름을 명시적으로 구분한다.

## 5. 테스트 체크리스트

`tests/test_{brand_id}_scraper.py`에 실제 HTML을 축약한 fixture를 두고 브라우저 없이 파싱을 검증한다. `Scraper(None, config)`로 `extract_products_from_html()`이나 상세 순수 파서를 직접 호출할 수 있다.

최소 확인 항목:

- 정상 config가 자동 탐색되고 display name/scraper key가 맞음
- config-only라면 registry가 `BaseScraper`를 반환함
- 실제 카드 HTML에서 name, price, URL, reference, category 추출
- 같은 상품 중복 제거와 상대 URL 결합
- JSON-LD 또는 전용 상세 파서의 설명·색상·소재·사이즈
- 잘못된 URL·셀렉터·정규식·설정 타입이 명확한 `ConfigError`를 냄
- 정리된 카테고리 시트명이 서로 충돌하지 않음

전체 테스트:

```powershell
uv run python -m unittest discover -s tests -v
```

특정 브랜드만 빠르게 실행하는 예:

```powershell
uv run python -m unittest tests.test_bottega_scraper -v
```

단위 테스트 통과 뒤에는 안전 업데이트 모드로 적은 카테고리를 실제 수집해 목록 수, 상세 실패, 스크롤 완료 여부를 확인한다. 라이브 사이트의 대규모 완전 교체는 마지막 검증 단계다.
