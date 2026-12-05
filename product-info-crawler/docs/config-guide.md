# 브랜드 설정 파일 가이드

`config/{brand_id}.json`은 브랜드 표시 정보, 목록·상세 파싱 규칙, 카테고리 URL을 정의한다. 앱은 `_`로 시작하지 않는 모든 JSON을 자동 탐색하며, 한 파일의 오류는 해당 브랜드에만 격리한다.

실제 파일은 표준 JSON이므로 아래 설명용 `jsonc` 예시의 주석은 넣을 수 없다. 새 파일은 `config/_template.json`을 복사해 만드는 편이 안전하다.

## 전체 예시

```jsonc
{
  "brand": {
    "id": "example_brand",              // 영문 소문자로 시작하는 식별자
    "display_name": "Example Brand",    // UI·Excel 파일에 보일 이름
    "scraper": "example_brand"           // registry에서 해석할 key
  },
  "google_sheets": {
    "service_account_file": "credentials/service_account.json",
    "spreadsheet_name": "Example Brand 상품 리스트"
  },
  "scraping_settings": {
    "headless": false,
    "scroll_pause_time": 3.0,
    "max_products_per_category": 1000,
    "max_scroll_loops": 40,
    "max_scroll_seconds": 420,
    "max_placeholder_retries": 3,
    "initial_wait_sec": 20,
    "page_load_timeout_sec": 90,
    "script_timeout_sec": 30,
    "inter_category_delay_sec": 5,
    "max_pages": 20,
    "fetch_detail": true,
    "detail_page_delay_sec": 3,
    "detail_checkpoint_interval": 5,
    "download_images": false,
    "process_images": false,
    "popup_selectors": ["#onetrust-accept-btn-handler"],
    "popup_xpaths": ["//button[contains(., '동의')]"]
  },
  "selectors": {
    "product_card": ".product-card",
    "lazy_placeholder": ".product-skeleton",
    "name": ".product-name",
    "price": ".product-price",
    "link": "a.product-link",
    "colors": ".product-color"
  },
  "reference": {
    "source": "regex",
    "target": "url",
    "pattern": "-p-([A-Z0-9]+)$"
  },
  "detail_selectors": {
    "description": ".product-description",
    "colors": ".selected-color",
    "material": ".product-material li",
    "sizes": ".size-option",
    "images": ".product-gallery img[src]"
  },
  "categories": {
    "Bag(Woman)": "https://www.example.com/kr/women/bags"
  }
}
```

필수 최상위 섹션은 `brand`, `selectors`, `categories`다. `google_sheets`, `scraping_settings`, `reference`, `detail_selectors`는 선택 사항이다.

## `brand`

| 키 | 필수 | 설명 |
|---|:---:|---|
| `id` | O | 체크포인트·기능 식별에 쓰는 고유 key |
| `display_name` | O | UI와 출력 파일에 보이는 이름 |
| `scraper` | O | `scrapers/{key}_scraper.py`를 찾는 key |

`id`와 `scraper`는 `^[a-z][a-z0-9_]*$` 형태이며 Python 예약어가 아니어야 한다. 탐색 중 `brand.id`가 대소문자 무시 기준으로 중복되면 뒤 파일을 오류로 격리한다.

전용 `scrapers/{scraper}_scraper.py`가 없으면 registry가 `BaseScraper`를 사용한다. 모듈이 존재하지만 내부 import가 실패하거나 규칙에 맞는 클래스가 없으면 config-only 폴백을 하지 않고 실제 코드 오류를 표시한다.

## `google_sheets`

Excel만 사용할 때는 전체 섹션을 생략할 수 있다. Google Sheets 저장을 선택했을 때만 다음 두 문자열과 실제 키 파일을 검증한다.

| 키 | Google 저장 시 필수 | 설명 |
|---|:---:|---|
| `service_account_file` | O | 프로젝트 루트 기준 또는 절대 경로의 JSON 키 |
| `spreadsheet_name` | O | Google Sheets 문서 제목과 정확히 같은 이름 |

키 파일의 서비스 계정 이메일에는 대상 문서의 편집 권한이 있어야 한다. Excel 앱 시작 경로에서는 Google 인증 라이브러리를 지연 import하므로 자격 증명 문제가 Excel 사용을 막지 않는다.

## `scraping_settings`

### 브라우저와 대기

| 키 | 허용 값 | 의미 |
|---|---|---|
| `headless` | boolean | Chrome 창 숨김. 봇 탐지가 엄격한 사이트는 `false` 권장 |
| `initial_wait_sec` | 0보다 큰 수 | 첫 페이지 body/콘텐츠 대기 상한 |
| `page_load_timeout_sec` | 0보다 큰 수 | Selenium 페이지 이동 timeout, 기본 90초 |
| `script_timeout_sec` | 0보다 큰 수 | async script timeout, 기본 30초 |
| `inter_category_delay_sec` | 0 이상 수 | 카테고리 사이 기본 대기. 실제 runner는 약간 랜덤화 |
| `popup_selectors` | 비어 있지 않은 문자열 배열 | 팝업 닫기 버튼 CSS 후보 |
| `popup_xpaths` | 비어 있지 않은 문자열 배열 | 팝업 닫기 버튼 XPath 후보 |

LV·Dior처럼 차단이 엄격한 사이트는 `headless: false`, 카테고리 사이 5초 이상을 출발점으로 권장한다. 속도를 지나치게 올리면 전체 소요 시간은 줄어도 CAPTCHA·빈 응답 가능성이 커진다.

### 목록과 스크롤

| 키 | 허용 값 | 의미 |
|---|---|---|
| `scroll_pause_time` | 0 이상 수 | 바닥 이동 후 다음 batch 대기 |
| `max_scroll_loops` | 0보다 큰 정수 | 바닥 도달+추가 로딩 cycle 상한 |
| `max_scroll_seconds` | 0보다 큰 수 | 카테고리당 스크롤 전체 시간 상한 |
| `max_placeholder_retries` | 0 이상 정수 | skeleton이 남았을 때 추가 재시도 |
| `max_products_per_category` | 0 이상 정수 | 결과 상한. `0`이면 무제한 |
| `max_pages` | 0보다 큰 정수 | 페이지네이션 scraper의 페이지 상한 |

`max_scroll_loops`의 한 번은 한 화면 이동이 아니라 현재 콘텐츠 바닥까지 이동한 뒤 다음 batch를 기다리는 cycle이다. loops/seconds 상한으로 끝까지 도달하지 못하면 runner가 완전 교체를 차단한다. `max_products_per_category`로 명시적으로 자른 결과는 의도된 상한으로 처리한다.

### 상세와 이미지

| 키 | 허용 값 | 의미 |
|---|---|---|
| `fetch_detail` | boolean | 상품 상세 페이지/API 보완 사용 |
| `detail_page_delay_sec` | 0 이상 수 | 상세 상품 사이 기본 대기 |
| `detail_checkpoint_interval` | 0보다 큰 정수 | N개마다 복구 JSON 저장 |
| `download_images` | boolean | 이미지 로컬 다운로드 |
| `process_images` | boolean | 다운로드 이미지를 배경 제거·1000×1000 처리 |

Streamlit 화면의 상세·이미지 체크박스는 해당 실행에서 config 값을 복사한 뒤 사용자 선택으로 덮어쓴다. 이미지 처리는 다운로드도 켜져 있어야 의미가 있다. 이미지 작업은 네트워크·디스크·CPU 사용량이 크므로 기본은 끄는 편이 안전하다.

## `selectors`

모든 selector 값은 문자열이어야 한다. 다음 네 값은 필수이며 빈 문자열일 수 없다.

| 키 | 필수 | 기준 요소 |
|---|:---:|---|
| `product_card` | O | 상품 하나의 최상위 반복 카드 |
| `name` | O | 카드 내부 상품명 |
| `price` | O | 카드 내부 가격 |
| `link` | O | 카드 내부 상세 링크 |
| `colors` |  | 카드에 직접 보이는 색상 |
| `lazy_placeholder` |  | 아직 로딩 중인 skeleton/placeholder |

공통 parser는 `product_card` 각각에서 내부 selector를 찾고 상대 링크를 카테고리 URL에 결합한다. `price`가 `content` 속성을 가지면 화면 문자열보다 그 값을 우선한다.

selector에 태그명을 불필요하게 고정하면 `h2`가 `div`로 바뀌는 작은 개편에도 실패한다. 고유 클래스만으로 충분하면 `.product-name`처럼 작성한다.

## `reference`

전체 섹션은 생략할 수 있다. 값이 있으면 객체여야 하고 `source`는 `attr` 또는 `regex`다.

### `source: "attr"`

```json
"reference": {
  "source": "attr",
  "attrs": ["data-pid", "data-sku"]
}
```

`attrs`는 비어 있지 않은 문자열 배열이며 카드·링크에서 앞 순서부터 확인한다. 생략하면 공통 후보(`data-pid`, `data-sku`, `data-id`, `id`)를 사용한다.

### `source: "regex"`

```json
"reference": {
  "source": "regex",
  "target": "any",
  "pattern": "([A-Z][A-Z0-9]{4,})"
}
```

- `target: "url"`: 상세 URL만 검사
- `target: "card"`: 카드·링크 속성 문자열 검사
- `target: "any"`: URL, 카드·링크 속성, 이미지 src까지 검사

`pattern`은 컴파일 가능한 비어 있지 않은 정규식이어야 한다. 캡처 그룹이 있으면 1번 그룹을, 없으면 전체 매칭을 SKU로 쓴다.

상품 identity는 reference 우선, 없으면 URL이다. 둘 다 없거나 같은 identity가 한 수집 결과에 중복되면 최종 저장이 차단되므로 새 브랜드에서 가장 먼저 확인할 값이다.

## `detail_selectors`

모든 값은 문자열이며 전부 선택 사항이다. 구조화 데이터로 이미 채운 필드는 selector 결과로 덮지 않는다.

| 키 | 결과 결합 방식 |
|---|---|
| `description` | 매칭 텍스트 중복 제거, 줄바꿈 |
| `colors` | 매칭 텍스트 중복 제거, 줄바꿈 |
| `material` | 매칭 텍스트 중복 제거, 줄바꿈 |
| `sizes` | 매칭 텍스트 중복 제거, `, ` |
| `images` | `src`/`data-src`의 http URL 중복 제거 |

조건부 DOM 의미나 여러 영역의 우선순위가 필요하면 config selector를 복잡하게 만들기보다 scraper의 `_fill_from_selectors()`를 오버라이드한다.

## `categories`

카테고리명과 URL의 객체이며 최소 한 항목이 필요하다.

```json
"categories": {
  "Bag(Woman)": "https://www.example.com/kr/women/bags",
  "Bag(Man)": "https://www.example.com/kr/men/bags"
}
```

- 카테고리 이름은 비어 있지 않은 문자열이어야 한다.
- URL은 공백 없는 `http://` 또는 `https://` 절대 URL이어야 한다.
- Excel 금지 문자 치환과 31자 제한 뒤 대소문자 무시 기준으로 같은 시트명이 되는 두 카테고리는 거부한다.
- JSON에 동일한 카테고리 key를 두 번 적으면 표준 JSON parser가 뒤 값을 사용하므로 작성 단계에서 중복 key를 만들지 않는다.

Excel 시트명은 카테고리명, Google Sheets 탭은 `{브랜드 display_name} : {카테고리명}`을 사용한다. 원래 이름 메타데이터를 기록해 정리 후 충돌을 fail closed 한다.

## 검증과 문제 해결

전체 config와 parser 회귀 테스트:

```powershell
uv run python -m unittest discover -s tests -v
```

앱 시작 시 `설정 오류`가 표시되면 해당 파일명과 메시지를 먼저 확인한다. 흔한 원인은 다음과 같다.

- 필수 selector가 빈 문자열인 `_template.json`을 `_` 없는 이름으로 복사한 뒤 덜 채움
- URL에 scheme이 없거나 공백·잘못된 port가 있음
- `reference.pattern`의 괄호나 escape가 잘못됨
- 횟수 설정에 소수·boolean을 넣거나 양수 필드에 0을 넣음
- 두 카테고리가 Excel 시트명 정리 후 같아짐
- Google Sheets를 선택했지만 key 파일 또는 문서 설정이 없음

스크롤 미완료 경고는 config 문법 오류가 아니라 라이브 수집 품질 경고다. `max_scroll_loops`, `max_scroll_seconds`, placeholder selector를 실제 페이지와 대조한 뒤 안전 업데이트로 다시 실행한다.
