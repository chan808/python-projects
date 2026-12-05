import sys
import types
import unittest
from unittest.mock import patch

from crawler_core.browser import BrowserStartupError, build_chrome_driver, managed_driver


class _Options:
    def add_argument(self, _argument):
        return None


class _Driver:
    def __init__(self):
        self.quit_called = False
        self.quit_call_count = 0

    def set_window_size(self, _width, _height):
        return None

    def set_page_load_timeout(self, _timeout):
        return None

    def set_script_timeout(self, _timeout):
        return None

    def quit(self):
        self.quit_called = True
        self.quit_call_count += 1


class BrowserStartupTest(unittest.TestCase):
    def test_configuration_failure_quits_created_driver(self) -> None:
        driver = _Driver()
        uc_module = types.ModuleType("undetected_chromedriver")
        uc_module.ChromeOptions = _Options
        uc_module.Chrome = lambda **_kwargs: driver

        manager_package = types.ModuleType("webdriver_manager")
        chrome_module = types.ModuleType("webdriver_manager.chrome")

        class ChromeDriverManager:
            def install(self):
                return "driver.exe"

        chrome_module.ChromeDriverManager = ChromeDriverManager

        with patch.dict(
            sys.modules,
            {
                "undetected_chromedriver": uc_module,
                "webdriver_manager": manager_package,
                "webdriver_manager.chrome": chrome_module,
            },
        ):
            with self.assertRaises(BrowserStartupError):
                build_chrome_driver(
                    {"scraping_settings": {"page_load_timeout_sec": "invalid"}}
                )

        self.assertTrue(driver.quit_called)

    def test_managed_driver_closes_once_and_neutralizes_destructor_retry(self) -> None:
        driver = _Driver()

        with patch("crawler_core.browser.build_chrome_driver", return_value=driver):
            with managed_driver({}) as yielded:
                self.assertIs(yielded, driver)

        self.assertEqual(driver.quit_call_count, 1)
        driver.quit()
        self.assertEqual(driver.quit_call_count, 1)


if __name__ == "__main__":
    unittest.main()
