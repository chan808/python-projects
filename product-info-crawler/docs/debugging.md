# 디버깅 가이드

## 차단 페이지 확인

차단 감지 시 `tmp_debug/{brand_id}/` 폴더에 HTML 스냅샷이 저장된다.

파일명 패턴: `{카테고리명}_{차단종류}_{날짜시간}.html`

브라우저로 열면 실제 차단 화면 내용 확인 가능.

## 상세 페이지 파싱 진단

`fetch_detail: true` 상태에서 각 카테고리의 처음 3개 상품 파싱 결과가 자동 저장된다.

```
tmp_debug/{brand_id}/diag_01.json
tmp_debug/{brand_id}/diag_02.json
tmp_debug/{brand_id}/diag_03.json
```

JSON 구조:
```json
{
  "url": "https://...",
  "detail": {
    "description": "...",
    "sizes": "...",
    "colors": "...",
    "material": "...",
    "image_urls": "..."
  }
}
```

매장 재고는 상품 상세 결과에 포함하지 않는다. `매장 재고 확인` 작업의 결과는 상품 파일 옆 `{브랜드명}_stock.xlsx`에 별도로 저장된다.

## 상세 수집 예외 로그

상세 페이지 수집 중 예외 발생 시 자동으로 기록된다.

```
tmp_debug/detail_errors.log
```

각 항목은 상품 URL + Python traceback으로 구성된다. diag 파일이 생성되지 않거나 특정 상품에서 계속 실패한다면 이 파일을 먼저 확인한다. 앱 전체 실행 오류와 저장 오류는 `.crawler_state/logs/crawler.log`에도 회전 기록된다.

## 재고 조회 진단

Dior 자동 조회는 `Dior_stock.xlsx`의 `결과`와 `확인시각` 열을 확인한다.

- 매장 열에 `O`가 있고 `결과`가 비어 있음: 해당 매장의 재고 확인 성공
- `결과`가 `재고없음`: 조회는 성공했지만 보유 매장이 없음
- `결과`가 `오류: ...`: API·네트워크·파싱 실패. 완료로 간주하지 않아 다음 `이어서` 실행에서 재시도

전체 새로고침 중 한 SKU가 실패하면 예전 매장 `O` 표시는 지워져 오래된 재고가 현재 값처럼 보이지 않는다. Dior의 GraphQL 오류 메시지와 네트워크 상태를 확인한다.

## 흔한 오류

| 오류 | 원인 | 해결 |
|---|---|---|
| `PermissionError: 엑셀 파일이 열려 있습니다` | 엑셀 파일이 열린 상태 | 파일 닫고 재실행 |
| `RuntimeError: 차단 페이지가 감지되었습니다` | 봇 차단 | `tmp_debug/` 스냅샷 확인 후 딜레이 조정 |
| `RuntimeError: 상품을 찾지 못했습니다` | 셀렉터 불일치 또는 차단 | HTML 스냅샷에서 실제 구조 확인 |
| `gspread.SpreadsheetNotFound` | Sheets 파일명 불일치 | `config.google_sheets.spreadsheet_name` 확인 |
| `ConfigError: 서비스 계정 키 파일이 없습니다` | credentials 파일 누락 | `credentials/service_account.json` 확인 |
| 상세 수집 후 색상/소재/설명 모두 빈값 | SPA 렌더링 전에 HTML 캡처됨 | `_wait_for_detail_content()` 오버라이드 확인, `detail_errors.log` 확인 |
| LV 조사표에 상품이 빠짐 | 선택 범위 또는 품번 누락 | 조회 대상 미리보기에서 선택한 시트와 품번을 확인 |
| Dior 재고 조회 오류 | GraphQL 상품 없음·서버 오류·네트워크 오류 | `_stock.xlsx`의 오류 요약 확인. 일시 오류는 내부 재시도 후에도 실패하면 다음 실행에서 재시도 |
