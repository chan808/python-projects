import random
import re
from decimal import Decimal, InvalidOperation
import time


_LOAD_MORE_XPATH = (
    "//button["
    "contains(., '더 보기') or contains(., '더보기') or contains(., '더 불러오기')"
    " or contains(., 'View more') or contains(., 'View More')"
    " or contains(., 'Load more') or contains(., 'Load More')"
    " or contains(., 'Show more') or contains(., 'Show More')"
    "]"
)


def human_scroll(driver, distance: int = None):
    """실제 사람이 스크롤하는 것처럼 작은 단위로 나누어 스크롤합니다."""
    # [수정] 스크롤 단위를 키워서 더 시원시원하게 내려가도록 함
    if distance is None:
        distance = driver.execute_script("return window.innerHeight") * random.uniform(1.2, 1.8)
    
    current_pos = driver.execute_script("return window.pageYOffset")
    target_pos = current_pos + distance
    
    # [수정] 단계를 줄여서 더 빠르게 스크롤
    steps = random.randint(2, 4)
    step_distance = distance / steps
    
    for _ in range(steps):
        move = step_distance * random.uniform(0.9, 1.1)
        driver.execute_script(f"window.scrollBy(0, {move});")
        time.sleep(random.uniform(0.05, 0.15))


def count_elements(driver, selector: str) -> int:
    """page_source를 파싱하지 않고 브라우저에서 직접 센다 (PLP HTML은 수 MB라 파싱 비용이 크다)."""
    if not selector:
        return 0
    try:
        return int(driver.execute_script("return document.querySelectorAll(arguments[0]).length;", selector))
    except Exception:
        return 0


def _at_page_bottom(driver, slack: int = 150) -> bool:
    try:
        return bool(driver.execute_script(
            "return (window.innerHeight + window.pageYOffset) >= "
            "(document.documentElement.scrollHeight - arguments[0]);",
            slack,
        ))
    except Exception:
        return True


def _scroll_to_content_bottom(driver, max_steps: int = 60) -> None:
    """현재 로드된 콘텐츠의 바닥까지 내려간다.
    한 루프에 한 화면씩만 내리면 첫 배치(수십 개)의 바닥에도 닿지 못해 다음 배치가
    영영 트리거되지 않는다 — 무한스크롤에서 첫 화면만 수집되던 원인."""
    for _ in range(max_steps):
        if _at_page_bottom(driver):
            return
        human_scroll(driver)
        time.sleep(random.uniform(0.15, 0.35))


def _click_load_more_buttons(driver) -> bool:
    from selenium.webdriver.common.by import By
    clicked = False
    try:
        for button in driver.find_elements(By.XPATH, _LOAD_MORE_XPATH):
            if not button.is_displayed():
                continue
            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", button)
            time.sleep(0.3)
            driver.execute_script("arguments[0].click();", button)
            clicked = True
            time.sleep(1.0)
    except Exception:
        pass
    return clicked


def scroll_until_lazy_content_loaded(
    driver,
    pause_time: float,
    product_card_selector: str,
    placeholder_selector: str,
    max_loops: int = 20,
    max_placeholder_retries: int = 3,
    stable_rounds_to_finish: int = 2,
    max_seconds: float = 300.0,
) -> dict:
    """무한스크롤 PLP를 끝까지 내려 모든 상품 카드를 DOM에 올린다.

    한 루프 = 로드된 콘텐츠 바닥까지 내려가서 다음 배치를 기다리는 한 사이클이므로
    max_loops는 "추가 로딩 배치 수"에 해당한다.
    반환: {product_count, placeholder_count, placeholder_retries, loops, reached_end}
    """
    started = time.monotonic()
    last_count = count_elements(driver, product_card_selector)
    stable_rounds = 0
    placeholder_retries = 0
    reached_end = False
    loops = 0

    while loops < max_loops and time.monotonic() - started < max_seconds:
        loops += 1
        _scroll_to_content_bottom(driver)
        clicked = _click_load_more_buttons(driver)
        time.sleep(pause_time * random.uniform(0.8, 1.2))

        product_count = count_elements(driver, product_card_selector)

        if product_count > last_count:
            last_count = product_count
            stable_rounds = 0
            continue

        if count_elements(driver, placeholder_selector) > 0 and placeholder_retries < max_placeholder_retries:
            # 스켈레톤이 남아 있으면 살짝 되올려 IntersectionObserver를 다시 발화시킨다
            placeholder_retries += 1
            driver.execute_script("window.scrollBy(0, -600);")
            time.sleep(pause_time)
            continue

        if clicked:
            continue

        stable_rounds += 1
        if stable_rounds >= stable_rounds_to_finish:
            reached_end = True
            break

    return {
        "product_count": count_elements(driver, product_card_selector),
        "placeholder_count": count_elements(driver, placeholder_selector),
        "placeholder_retries": placeholder_retries,
        "loops": loops,
        "reached_end": reached_end,
    }


def parse_price_value(raw_price):
    """Normalize localized integer prices without treating decimals as digits.

    Korean storefronts occasionally expose schema/content prices as floats or
    decimal strings (for example ``1900000.00``). Simply stripping every
    non-digit would multiply those values by 10 or 100. Thousands separators
    are removed, while a final one- or two-digit group is treated as a decimal
    fraction and truncated because the workbook price contract is integer.
    """

    if raw_price in (None, "") or isinstance(raw_price, bool):
        return None
    if isinstance(raw_price, (int, float, Decimal)):
        try:
            numeric = Decimal(str(raw_price))
        except (InvalidOperation, ValueError):
            return None
        return int(numeric) if numeric.is_finite() else None

    compact = re.sub(r"[^\d.,+-]", "", str(raw_price).strip())
    if not compact or not any(character.isdigit() for character in compact):
        return None

    last_dot = compact.rfind(".")
    last_comma = compact.rfind(",")
    separator_index = max(last_dot, last_comma)
    fractional_digits = (
        len(compact) - separator_index - 1 if separator_index >= 0 else 0
    )
    has_decimal_fraction = separator_index >= 0 and fractional_digits in {1, 2}

    if has_decimal_fraction:
        integer_part = re.sub(r"[^\d+-]", "", compact[:separator_index])
        fractional_part = re.sub(r"\D", "", compact[separator_index + 1 :])
        normalized = f"{integer_part or '0'}.{fractional_part}"
    else:
        normalized = re.sub(r"[^\d+-]", "", compact)

    try:
        numeric = Decimal(normalized)
    except InvalidOperation:
        return None
    return int(numeric) if numeric.is_finite() else None


def parse_price(tag):
    content_price = tag.get("content")
    if content_price:
        return parse_price_value(content_price)

    return parse_price_value(tag.get_text(strip=True))
