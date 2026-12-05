# product-info-crawler

명품 브랜드 상품 정보 수집기. Streamlit은 화면과 입력만 담당하고, 실행·검증·저장은 `crawler_core`가 담당한다. 상품 결과는 Excel 또는 Google Sheets에 저장하고, LV·Dior 매장 재고는 별도 Excel 워크플로로 관리한다.

## 개발 환경

- Python 3.11 + `uv`
- 설치: `설치.bat` 또는 `uv sync --locked --python 3.11`
- 실행: `실행.bat` 또는 `uv run streamlit run main.py`
- 테스트: `uv run python -m unittest discover -s tests -v`
- `실행.bat`는 자동 `git pull`을 하지 않는다. 사용자의 로컬 변경과 실행 버전을 예고 없이 바꾸지 말 것.

## 두 가지 사용 목적

1. **상품 정보 수집** — 카테고리 목록과 선택적 상세정보를 수집해 Excel/Sheets에 반영한다. 기본은 레퍼런스, 없으면 URL 기준의 안전 업데이트(UPSERT)다.
2. **매장 재고 확인** — LV는 선택한 품번과 공식 상품 링크로 수동 조사표를 만들고, Dior는 매장 재고를 `Dior_stock.xlsx`에 갱신한다.

상품 파일 스키마는 다음 10열이다. 재고는 상품 파일에 섞지 않는다.

```text
번호 | 상품명 | 레퍼런스 | 색상 | 소재 | 카테고리 | 가격 | 사이즈 | 설명 | 링크
```

## v2 구조에서 지켜야 할 경계

- `main.py`: Streamlit 렌더링, 입력 수집, 진행 이벤트 표시
- `crawler_core/runner.py`: 브라우저 생명주기, 카테고리 실행, 상세 복구, 품질 게이트, 최종 저장
- `crawler_core/inventory_runner.py`: 재고 provider 선택, 재시도, 중간 저장, 실행 요약
- `crawler_core/models.py`·`schema.py`: `ProductRecord`, write mode, 품질 결과, 단일 출력 스키마
- `crawler_core/storage.py`: Excel/Google Sheets 공통 저장 계약
- `crawler_core/checkpoints.py`: 최종 산출물과 분리된 상세 수집 체크포인트
- `scrapers/`: 사이트별 파싱 어댑터. 레거시 dict는 core 경계에서 typed record로 바꾼다.

새 실행 흐름을 `main.py`에 다시 넣지 말고 UI와 무관한 로직은 core에 둔다. 저장 헤더를 별도 유틸에 중복 정의하지 말고 `crawler_core.schema.SHEET_HEADERS`를 사용한다.

## 저장 안전 정책

- 기본 `UPSERT`: identity가 같은 행은 비어 있지 않은 새 필드만 반영하고, 이번 수집에서 보이지 않은 기존 행을 보존한다.
- `OVERWRITE`: 기존 대비 50% 미만 급감 또는 미완료 스크롤이면 기본 차단한다. 위험 override는 이 운영 경고만 해제하며 필수값 누락·중복 identity는 우회하지 못한다.
- `APPEND`: 기존 행 아래에 그대로 붙으므로 동일 상품이 중복될 수 있다.
- 기존 헤더가 스키마와 다르면 fail closed 한다. 기존 행을 지우며 "수리"하지 않는다.
- Excel은 파일 잠금을 확인하고, 기존 파일을 `.backups`에 백업한 뒤 같은 디렉터리의 임시 파일을 `os.replace`로 원자 교체한다. 최근 백업 5개를 유지한다.
- Google Sheets는 같은 병합·검증 계약을 쓰지만 원격 API상 원자 교체와 로컬 백업을 보장하지 못한다. 이 한계를 경고로 노출한다.
- 상세 체크포인트는 `.crawler_state/checkpoints`에 원자 저장한다. 완료 identity만 복구하고 실패·pending 항목은 재시도한다. 최종 저장과 상세 완료가 모두 성공한 뒤에만 정리한다.

## 지원 브랜드

`config/*.json`은 언더스코어로 시작하는 파일을 제외하고 자동 탐색한다. 현재 18개 설정이 있다.

| 브랜드 | 설정 | 주 데이터 소스 / 특이점 |
|---|---|---|
| Louis Vuitton | `config/lv.json` | 목록 `__NEXT_DATA__`+DOM 병합, 상세 `window.__NUXT__`; 공식 상품 링크가 담긴 수동 재고 조사표 |
| Dior | `config/dior.json` | 상세·재고 GraphQL API(`api-fashion.dior.com`), 구조화된 API 오류와 내부 재시도 |
| Gucci | `config/gucci.json` | JSON-LD + DOM(`ul.product-details-list`), `?page=N` 페이지네이션 |
| Celine | `config/celine.json` | DOM(`div.m-accordion__panel`) + JSON-LD 이미지 |
| Bottega Veneta | `config/bottega.json` | JSON-LD + `.l-pdp__*` 셀렉터; 셀렉터 검증 완료, 전량 실수집은 별도 확인 필요 |

그 밖의 설정 브랜드: Balenciaga, Berluti, Boucheron, Bulgari, Burberry, Cartier, Chaumet, Damiani, Fendi, Loro Piana, Miu Miu, Prada, Saint Laurent. 각 설정에는 전용 파서 테스트가 있지만 실제 사이트 개편·지역 응답·봇 차단은 실행 시 다시 검증해야 한다.

Dior 자동 재고 조회는 성공 또는 명시적 `재고없음`만 완료로 간주하고, API/파싱 오류는 `오류: ...`로 기록해 다음 이어서 실행에서 재시도한다. 동일 SKU가 여러 카테고리에 있을 수 있으므로 재개 키는 `(카테고리, SKU)`다.

## 브랜드별 도메인 지식

### Louis Vuitton

- 카테고리 `__NEXT_DATA__`는 SSR 초기 배치만 담을 수 있어 DOM 카드와 URL 기준으로 병합해야 한다.
- 상세는 Nuxt SSR 앱의 `window.__NUXT__.data`가 1차 소스다. 설명·색상·소재·이미지를 구조화 데이터에서 읽고 DOM을 폴백으로 쓴다.
- DOM 설명: `p.lv-product__description`
- 치수: `div.lv-product-dimension bdo`
- 색상: `button.lv-product-variations__selector`의 "소재" 값, 없으면 특징 목록 일부
- 소재: `div.lv-product-detailed-features__description ul > li`
- `lazy_placeholder` 셀렉터가 실제 스켈레톤 외 요소까지 잡으면 수집 완료 뒤에도 불필요한 재시도를 소모할 수 있다.

### Dior

- 상품 상세와 매장 재고는 GraphQL을 우선 사용하고 실패 시 상품 상세만 DOM 공통 경로로 폴백한다.
- GraphQL `errors`를 빈 재고로 바꾸지 않는다. 상품 없음, 영구 오류, 재시도 가능한 네트워크/서버 오류를 구분한다.

### Gucci

- 무한스크롤이 아니라 `?page=N` 페이지네이션을 사용한다.
- 상세는 JSON-LD를 우선하고 `ul.product-details-list` DOM으로 보완한다.

### Bottega Veneta

- 태그+클래스 조합보다 `.c-product__name`, `.l-pdp__colorname` 같은 클래스 중심 셀렉터가 실제 마크업 변경에 덜 취약했다.
- 목록 `data-pid`와 상세 JSON-LD `sku`가 다를 수 있다. 예: `766014VCPP11139` 대 `813122207`. 이미지/상품 identity에는 목록 SKU를 우선한다.

## 새 브랜드는 config부터 시작한다

목록 카드 파싱, SKU 추출, JSON-LD 상세 폴백은 `BaseScraper`에 있다. `config/_template.json`을 복사해 필수 셀렉터와 URL을 채운다. `scrapers/{key}_scraper.py`가 없으면 registry는 해당 모듈이 실제로 없는 경우에만 `BaseScraper`로 폴백한다. 존재하는 모듈 안의 import 오류는 숨기지 않는다.

config 탐색은 파일별 오류를 격리한다. 식별자, http(s) 절대 URL, 필수 셀렉터, 정규식, 설정 타입·범위, Excel 시트명 정리 후 충돌을 검증한다. Google 설정은 Excel 실행에 필수가 아니며 Google Sheets를 선택했을 때만 자격 증명 파일까지 검증한다.

자세한 절차는 [docs/add-brand.md](docs/add-brand.md), 전체 키는 [docs/config-guide.md](docs/config-guide.md)를 참고한다.

## 이미지 처리

`download_images`와 `process_images`가 모두 켜졌을 때 원본을 1000×1000 투명 PNG로 만든다. 원본 알파가 있으면 재추론하지 않고, 없으면 `rembg` 마스크와 배경색 기반 경계 보정을 적용한다. rembg 세션은 전역에서 재사용하며 모델은 `REMBG_MODEL` 환경변수로 바꾼다.

## 참고 문서

- [아키텍처 및 폴더 구조](docs/architecture.md)
- [새 브랜드 추가 방법](docs/add-brand.md)
- [브랜드 설정 파일 가이드](docs/config-guide.md)
- [봇 탐지 대응](docs/bot-detection.md)
- [Google Sheets 설정](docs/gsheet-setup.md)
- [디버깅 가이드](docs/debugging.md)
