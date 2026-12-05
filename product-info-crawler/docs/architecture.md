# 아키텍처 및 폴더 구조

## 설계 목표

v2는 검증된 브랜드 파서를 유지하면서 실행·저장 책임을 Streamlit에서 분리했다. 핵심 원칙은 다음과 같다.

- UI를 새로고침해도 핵심 실행 로직을 단위 테스트할 수 있어야 한다.
- 부분 수집을 정상 전체 결과로 오인해 기존 Excel/Sheets를 지우지 않아야 한다.
- 장시간 상세·재고 조회가 중단되어도 완료한 작업을 재사용하고 오류 항목은 재시도해야 한다.
- 새 브랜드는 가능한 한 config만 추가하고, 특수 사이트만 Python 파서를 작성해야 한다.

## 기술 스택

| 분류 | 기술 |
|---|---|
| 런타임·의존성 | Python 3.11, uv |
| UI | Streamlit |
| 브라우저 자동화 | undetected-chromedriver + Selenium |
| HTML 파싱 | BeautifulSoup4 |
| Excel | openpyxl |
| Google Sheets | gspread + google-auth |
| 이미지 | Pillow, rembg, OpenCV |
| 테스트 | 표준 라이브러리 `unittest` |

## 계층과 의존 방향

```text
main.py (입력·화면·다운로드)
  ├─ CrawlRunner ───────────────┐
  │   ├─ managed_driver         │
  │   ├─ scraper registry       ├─ ProductRecord / QualityReport / SaveResult
  │   ├─ CheckpointStore        │
  │   └─ ProductStore ──────────┘
  │        ├─ ExcelProductStore
  │        └─ CategoryPrefixStore(GoogleSheetsProductStore)
  ├─ lv_inventory_checklist (LV 수동 조사표)
  └─ InventoryRunner
       ├─ InventoryProvider(Dior)
       └─ stock_excel
```

`main.py`는 사용자가 고른 값을 request로 만들고 core event를 화면에 표시한다. 브라우저 수명, 카테고리 격리, 체크포인트, 품질 판정, 저장 트랜잭션은 UI와 무관한 runner가 소유한다.

## 폴더 구조

```text
product-info-crawler/
├── main.py                         # Streamlit UI
├── crawler_core/
│   ├── browser.py                  # Chrome 생성과 항상-종료 컨텍스트
│   ├── capabilities.py             # 재고 화면 지원 브랜드와 자동 조회 provider
│   ├── checkpoints.py              # 상세 수집 원자적 JSON 체크포인트
│   ├── inventory_runner.py         # UI 독립 재고 오케스트레이션
│   ├── logging_utils.py            # 회전 로그
│   ├── models.py                   # ProductRecord, write mode, quality/save 모델
│   ├── run_types.py                # request, event, category/run summary
│   ├── runner.py                   # 상품 수집 오케스트레이션
│   ├── schema.py                   # Excel/Sheets 단일 헤더 계약
│   ├── storage.py                  # 안전 Excel/Google Sheets store
│   └── store_adapters.py           # Google 탭 브랜드 prefix 어댑터
├── scrapers/
│   ├── base_scraper.py             # 공통 목록·상세 템플릿
│   ├── registry.py                 # scraper 동적 로딩/BaseScraper 폴백
│   └── {brand}_scraper.py          # 특수 사이트 구현
├── config/
│   ├── _template.json              # 자동 탐색에서 제외되는 템플릿
│   └── {brand}.json                # 브랜드·카테고리·셀렉터 설정
├── utils/
│   ├── config_loader.py            # 파일별 격리 탐색과 엄격한 유효성 검사
│   ├── excel_helper.py             # 레거시 호환 Excel API
│   ├── gsheet_helper.py            # 인증·레거시 호환 Sheets API
│   ├── stock_excel.py              # 재고 파일 비파괴 마이그레이션/원자 저장
│   ├── dior_stock_api.py           # Dior GraphQL 상세·재고
│   └── helper/image/debug 모듈
├── .crawler_state/
│   ├── checkpoints/                # 최종 산출물이 아닌 복구 상태
│   └── logs/crawler.log            # 최대 2MB × 현재+백업 3개 회전
├── credentials/service_account.json # Google 사용 시에만 필요, git 제외
├── tmp_debug/{brand_id}/           # 차단·빈 결과 HTML 및 진단
└── tests/                           # 파서·core·저장·재고 회귀 테스트
```

## 상품 데이터 계약

스크래퍼는 호환성을 위해 dict를 반환할 수 있지만, runner 경계에서 `ProductRecord`로 변환한다. 내부 `_detail_status` 같은 키는 metadata로 분리되어 상품 시트에 유출되지 않는다.

Excel과 Google Sheets의 단일 헤더는 `crawler_core.schema.SHEET_HEADERS`다.

```text
번호 | 상품명 | 레퍼런스 | 색상 | 소재 | 카테고리 | 가격 | 사이즈 | 설명 | 링크
```

- identity는 `reference`를 우선하고 없으면 `url`을 사용한다.
- `번호`는 store가 최종 행 순서에서 생성한다.
- 스크래퍼의 추가 공개 필드는 record에 보존할 수 있지만 위 스키마에 정의되지 않으면 상품 시트에 쓰지 않는다. `image_urls`는 이미지 처리 입력이다.
- 기존 헤더는 이름과 순서가 정확히 같아야 한다. 불일치 시 `SchemaMismatchError`를 내고 기존 데이터를 변경하지 않는다.
- 정리·길이 제한 후 같은 시트명이 되는 두 카테고리는 config 단계 또는 저장 단계에서 차단한다. 원래 이름을 Excel A1 주석/Google A1 note로 기록해 충돌을 방지한다.

## 상품 수집 실행 플로우

```text
CrawlRunner.run(request, store)
  ├─ scraper class 해석
  ├─ 필요한 경우 Chrome 시작
  ├─ 카테고리별 격리 실행
  │   ├─ 기존 store 행 읽기
  │   ├─ parse_category()
  │   ├─ 체크포인트/기존 export의 완료 상세 복구
  │   ├─ enrich_with_details() + 주기적 체크포인트
  │   ├─ ProductRecord 변환 및 품질 평가
  │   ├─ 품질 게이트
  │   └─ store.save_category()
  ├─ 성공·보호 차단·실패 요약
  └─ 예외 여부와 관계없이 Chrome 종료
```

카테고리 실패는 다른 카테고리를 중단시키지 않는다. 화면 event handler가 실패해도 수집·저장은 계속하며 오류를 실행 요약에 제한적으로 남긴다.

### 품질 게이트

| 검증 | 모든 모드에서 저장 차단 | 완전 교체 차단 | 위험 override 가능 |
|---|:---:|:---:|:---:|
| 수집 결과 0건 | O | O | X |
| 상품명 누락 | O | O | X |
| 카테고리 누락 | O | O | X |
| 대상 카테고리 불일치 | O | O | X |
| 레퍼런스와 URL 모두 누락 | O | O | X |
| 비정상 상품 URL | O | O | X |
| 중복 identity | O | O | X |
| 기존 대비 50% 미만 급감 |  | O | O |
| 기존/신규 identity 겹침 10% 미만(각 3개 이상) |  | O | O |
| 스크롤 미완료 |  | O | O |
| 상세 수집 미완료 |  | O | X |
| 가격 누락 80% 이상(3건 이상) |  | O | X |
| 가격 누락 | 경고 | 경고 | 해당 없음 |

구조 오류는 저장 의미 자체가 불명확하므로 UPSERT·APPEND에도 저장하지 않는다. 위험 override는 사이트 결과를 사람이 검증한 뒤 급감·구성 급변·스크롤 경고만 해제하는 수단이다.

## 저장 계약

### 세 가지 write mode

- `UPSERT`(기본): incoming identity가 기존 행과 같으면 비어 있지 않은 새 값만 반영한다. incoming에 없는 기존 행과 새 결과의 빈칸에 대응하는 기존 상세값을 보존한다.
- `OVERWRITE`: 최종 행은 incoming만 남는다. 품질 게이트를 통과해야 한다.
- `APPEND`: 기존 행 뒤에 incoming을 그대로 붙인다. identity 중복을 제거하지 않으므로 사용자가 의도적으로 이력을 쌓을 때만 쓴다.

### ExcelProductStore

1. Excel/LibreOffice 잠금 파일과 다른 crawler의 전용 lock을 확인한다.
2. 기존 workbook과 정확한 헤더를 읽고 최종 결과를 메모리에서 만든다.
3. 목적지와 같은 폴더의 임시 `.xlsx`를 완성하고 `fsync`한다.
4. 기존 파일이 있으면 `.backups/{파일명}.{UTC시각}.backup.xlsx`를 만든다.
5. `os.replace`로 목적지를 원자 교체한다.
6. 최근 백업 5개를 유지한다.

교체 전에 실패하면 기존 목적지는 남는다. 사용 중인 파일에는 쓰지 않고 사용자가 닫도록 안내한다. 셀 값이 `=`로 시작해도 수식이 아니라 문자열로 저장해 formula injection을 막는다.

### GoogleSheetsProductStore

Excel과 동일한 스키마·병합·품질 계약을 사용한다. Google 탭 이름은 `CategoryPrefixStore`가 `{브랜드명} : {카테고리명}`으로 바꾼다. 원격 전체 교체는 기존 데이터를 먼저 `clear`하지 않고 한 번의 values update로 새 행과 오래된 tail의 빈칸을 함께 보낸다.

다만 Google API는 로컬 파일의 `os.replace` 같은 원자성과 자동 백업을 제공하지 않는다. `SaveResult.atomic=False`와 사용자 경고가 이 차이를 명시한다. 네트워크 장애 시 Google 버전 기록을 복구 수단으로 사용한다.

## 체크포인트와 상세 재개

`CheckpointStore`는 브랜드+카테고리 이름으로 안전한 경로를 만들고 category URL도 payload에 기록한다. URL이 바뀐 체크포인트는 잘못 재사용하지 않는다.

```text
enrich_with_details(products)
  ├─ 이미 complete: 건너뜀
  ├─ failed/pending: 다시 parse_detail()
  ├─ detail_checkpoint_interval마다 JSON 원자 저장
  └─ 마지막 tail도 저장
```

복구 시 identity가 같고 상태가 완료인 상품의 상세 필드만 현재 목록에 합친다. 이전 실패 메시지는 진단용으로 유지하지만 완료 표시로 바꾸지 않는다. 상세 실패가 0이고 최종 store 저장까지 성공해야 체크포인트를 삭제한다. 따라서 체크포인트 파일이 최종 Excel/Sheets처럼 보이는 일도, 부분 상세가 성공으로 확정되는 일도 없다.

## 카테고리 파싱 플로우

```text
BaseScraper.parse_category(category_name, url)
  ├─ _before_navigate()
  ├─ driver.get(url)
  ├─ body 및 브랜드별 콘텐츠 대기
  ├─ _dismiss_known_popups()
  ├─ _scroll_for_lazy_content()
  ├─ 봇 차단 감지/진단 스냅샷
  └─ extract_products_from_html()
```

### 무한스크롤 처리

`scroll_until_lazy_content_loaded()`의 1루프는 현재 로드된 콘텐츠 바닥까지 이동하고 다음 배치를 기다리는 한 사이클이다. 한 화면만 움직이면 첫 배치의 바닥에 닿지 못해 카드 수가 그대로이고 조기 종료할 수 있다.

종료 조건은 단순한 카드 수 무변화가 아니라 바닥에 도달한 뒤에도 카드가 늘지 않는 상태다. `max_scroll_loops` 또는 `max_scroll_seconds` 상한에 먼저 걸리면 `reached_end: false`와 `last_scroll_note`를 남기고, 완전 교체 품질 게이트가 이를 차단한다. `max_products_per_category`의 명시적 상한으로 잘린 경우는 의도된 결과로 본다.

Gucci와 Prada 계열은 페이지네이션을 사용한다. 페이지 렌더링은 한 번 재시도하며, 후속 페이지가 반복 실패하면 기존 수집분에 `last_scroll_note`를 붙여 부분 결과로 처리하고 완전 교체를 차단한다.

## 상세 정보 파싱

공통 우선순위는 다음과 같다.

1. 브랜드별 `__NEXT_DATA__` 또는 구조화 API
2. `application/ld+json`의 `@type: Product`
3. `detail_selectors`와 브랜드별 DOM 보정

```text
BaseScraper.parse_detail(url)
  ├─ 페이지 이동 및 _wait_for_detail_content()
  ├─ 차단 페이지 검사
  ├─ _parse_detail_from_next_data()  # 없으면 JSON-LD 폴백
  ├─ 페이지 이미지 메타데이터
  └─ _fill_from_selectors()
```

### Louis Vuitton

카테고리의 `__NEXT_DATA__`는 SSR 초기 배치만 포함할 수 있으므로 DOM 카드와 URL 기준으로 병합한다. 상세 페이지는 Nuxt 앱이므로 `window.__NUXT__.data`에서 설명·색상·소재·이미지를 우선 읽고 DOM으로 보완한다.

| 필드 | DOM 폴백 |
|---|---|
| 설명 | `p.lv-product__description` |
| 사이즈 | `div.lv-product-dimension bdo` |
| 색상 | `button.lv-product-variations__selector` 중 "소재" 값, 없으면 특징 목록 |
| 소재 | `div.lv-product-detailed-features__description ul > li` 일부 |

LV 재고 화면은 선택한 시트와 품번으로 수동 조사표를 만든다. 공식 상품 링크를 포함하고 재고 상태를 ‘미조회’로 초기화한다.

### Dior

상품 상세는 GraphQL을 우선하고 실패할 때 공통 DOM 경로를 사용한다. 재고 GraphQL은 응답의 `errors` 또는 잘못된 구조를 빈 재고로 바꾸지 않고 명시적 예외로 유지한다.

### Bottega Veneta

목록 `data-pid`와 상세 JSON-LD `sku`가 다를 수 있으므로 목록 identity를 우선한다. 실제 관찰 예시는 `766014VCPP11139` 대 `813122207`이다.

## 재고 확인 플로우

Dior의 자동 조회 결과는 상품 시트와 분리된 `Dior_stock.xlsx`에 저장한다.

```text
InventoryRunner.run(request)
  ├─ main Excel에서 선택 시트의 (category, SKU, name, URL) 읽기
  ├─ category+SKU 중복 제거
  ├─ 전체 새로고침 또는 완료 결과 제외
  ├─ SKU별 조회와 provider별 재시도
  ├─ interval마다 stock Excel 원자 저장
  └─ 마지막 결과 저장 및 요약
```

- 성공한 매장 결과 또는 명시적 `재고없음`만 완료로 취급한다.
- `오류: ...`는 오래된 매장 표시를 지우고 다음 이어서 실행에서 재시도한다.
- 이어서 키는 SKU 하나가 아니라 `(카테고리 시트명, SKU)`다.
- 레거시 재고 파일은 열 위치가 아니라 헤더 이름으로 읽고, 기존 매장 열을 이동하지 않은 채 `확인시각` 등 누락 열만 뒤에 추가한다.
- 재고 파일도 같은 폴더의 임시 파일을 완성한 뒤 원자 교체하며 열린 Excel을 덮지 않는다.

## config 탐색과 scraper registry

`discover_brand_configs_with_errors()`는 `config/*.json` 중 `_`로 시작하지 않는 파일을 읽는다. 한 파일의 JSON·타입·URL·셀렉터 오류는 해당 브랜드만 격리하고 정상 브랜드 목록은 유지한다.

검증 범위에는 brand/scraper 식별자, 필수 셀렉터, http(s) 절대 URL, reference 정규식, 시간·횟수 타입/범위, 정리 후 Excel 시트명 충돌이 포함된다. `google_sheets`는 Excel 전용 실행에는 선택 사항이고 Google 저장 선택 시에만 키 경로와 문서명을 필수로 검증한다.

registry는 `scrapers.{key}_scraper`와 `{Key}Scraper` 규칙을 따른다. 요청한 모듈 자체가 없으면 `BaseScraper`를 반환해 config-only 브랜드를 지원한다. 모듈 내부 dependency 누락이나 잘못된 클래스는 실제 결함이므로 폴백으로 숨기지 않는다.

## 이미지 처리

`download_images`와 `process_images`가 켜지면 원본을 1000×1000 투명 PNG로 만든다.

```text
원본 alpha가 있음 → 원본 alpha 사용
원본 alpha가 없음 → rembg(u2net)
  → 상품 주변 ring의 스튜디오 배경색 추정
  → 경계 band에서 배경색 거리로 alpha 보정
  → 상품에 둘러싸인 평평한 배경 영역 투명화
→ alpha bbox crop → 4% 여백 → 중앙 배치
```

- LV의 누끼 WebP처럼 원본 alpha가 있으면 모델을 다시 돌리지 않는다.
- rembg 세션은 프로세스에서 한 번 생성해 재사용한다.
- 모델은 `REMBG_MODEL` 환경변수로 바꿀 수 있다(기본 `u2net`).
- 같은 결과 PNG가 있으면 건너뛰므로 알고리즘 변경 후 재생성하려면 대상 상품 이미지 파일을 별도로 정리해야 한다.

## 테스트

전체 회귀 테스트는 실제 네트워크나 브라우저를 요구하지 않도록 fake driver/store/provider를 주입한다.

```powershell
uv run python -m unittest discover -s tests -v
```

브랜드를 추가할 때는 최소한 config 검증, registry 해석, 실제 HTML 조각의 목록/상세 파싱 테스트를 함께 추가한다.
