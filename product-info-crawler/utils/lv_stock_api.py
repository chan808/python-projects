# execute_async_script(script, sku) 호출 시 arguments = [sku, callback] 순으로 주입됨
_FETCH_SCRIPT = """
const sku = arguments[0];
const resolve = arguments[arguments.length - 1];
fetch('https://api.louisvuitton.com/eco-eu/search-merch-eapi/v1/kor-kr/stores/query', {
    method: 'POST',
    headers: {
        'client_id': '607e3016889f431fb8020693311016c9',
        'client_secret': '60bbcdcD722D411B88cBb72C8246a22F',
        'content-type': 'application/json',
        'accept': 'application/json'
    },
    body: JSON.stringify({
        country: 'KR',
        latitudeCenter: '38.6',
        longitudeCenter: '126.9',
        latitudeA: '37.7',
        longitudeA: '124.6',
        latitudeB: '33.2',
        longitudeB: '129.6',
        query: 'kr',
        flagShip: false,
        clickAndCollect: false,
        skuId: sku,
        pageType: 'productsheet'
    })
})
.then(r => r.json())
.then(data => resolve({ok: true, data}))
.catch(e => resolve({ok: false, error: e.toString()}));
"""


def _parse_available_stores(hits: list) -> list[str]:
    stores = []
    for hit in hits:
        props = {p["name"]: p["value"] for p in hit.get("additionalProperty", [])}
        if props.get("stockAvailability") == "true":
            name = hit.get("name", "")
            if name:
                stores.append(name)
    return stores


def fetch_stores_with_stock_via_driver(driver, sku: str) -> list[str]:
    """
    Selenium 브라우저 컨텍스트에서 LV 재고 API를 조회합니다.
    Akamai 우회를 위해 브라우저 쿠키(_abck)가 필요하므로,
    호출 전 driver가 LV 도메인 상품 페이지에 있어야 합니다.

    반환: 재고 보유 매장명 리스트 (재고 없음 = 빈 리스트, API 오류 = RuntimeError)
    """
    result = driver.execute_async_script(_FETCH_SCRIPT, sku)
    if not result.get("ok"):
        raise RuntimeError(f"fetch 실패: {result.get('error')}")

    data = result.get("data")
    if not isinstance(data, dict):
        raise RuntimeError(f"응답 형식 오류: {type(data)}")

    # Akamai가 막으면 hits 대신 message/ref/ip 키가 옴
    if "message" in data and "hits" not in data:
        raise RuntimeError(f"Akamai 차단: {data.get('message')} (ref: {data.get('ref')})")

    hits = data.get("hits")
    if hits is None:
        raise RuntimeError(f"응답에 hits 없음. 실제 키: {list(data.keys())}")

    return _parse_available_stores(hits)
