from __future__ import annotations

import random
import time
from contextlib import contextmanager
from typing import Iterator


class BrowserStartupError(RuntimeError):
    pass


def _quit_driver(driver: object) -> None:
    """Close Chrome once and silence undetected-chromedriver's second quit.

    On Windows, undetected-chromedriver's destructor calls ``quit()`` again
    after a successful explicit close and can print ``WinError 6`` even though
    the browser shut down normally. Replacing the instance method only after a
    successful close keeps real shutdown failures retryable by the destructor.
    """

    try:
        driver.quit()
    except Exception:
        return
    try:
        driver.quit = lambda: None
    except Exception:
        pass


def build_chrome_driver(config: dict):
    # Keep heavyweight browser dependencies lazy. Config validation, Excel-only
    # inspection and unit tests should still work before the first environment sync.
    try:
        import undetected_chromedriver as uc
        from webdriver_manager.chrome import ChromeDriverManager
    except ImportError as exc:
        raise BrowserStartupError(
            "브라우저 패키지가 설치되지 않았습니다. 설치.bat을 먼저 실행하세요."
        ) from exc

    scraping_settings = config.get("scraping_settings") or {}
    chrome_options = uc.ChromeOptions()

    if scraping_settings.get("headless", False):
        chrome_options.add_argument("--headless")
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument("--lang=ko-KR")
    chrome_options.add_argument("--start-maximized")

    driver = None
    try:
        driver_path = ChromeDriverManager().install()
        driver = uc.Chrome(
            options=chrome_options,
            driver_executable_path=driver_path,
            use_subprocess=True,
        )
        driver.set_window_size(1920, 1080)
        page_load_timeout = float(scraping_settings.get("page_load_timeout_sec", 90))
        script_timeout = float(scraping_settings.get("script_timeout_sec", 30))
        if page_load_timeout <= 0 or script_timeout <= 0:
            raise ValueError("browser timeouts must be positive")
        driver.set_page_load_timeout(page_load_timeout)
        driver.set_script_timeout(script_timeout)
        time.sleep(random.uniform(0.5, 1.0))
    except Exception as exc:
        if driver is not None:
            _quit_driver(driver)
        raise BrowserStartupError(
            "Chrome 브라우저를 시작하지 못했습니다. Chrome 설치와 네트워크 연결을 확인하세요."
        ) from exc
    return driver


@contextmanager
def managed_driver(config: dict, required: bool = True) -> Iterator[object]:
    driver = build_chrome_driver(config) if required else None
    try:
        yield driver
    finally:
        if driver is not None:
            _quit_driver(driver)
