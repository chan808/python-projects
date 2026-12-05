import unittest
from types import SimpleNamespace
from unittest.mock import patch

from scrapers.base_scraper import BaseScraper
from scrapers.registry import get_scraper_class


class RegistryTest(unittest.TestCase):
    def test_existing_well_named_subclass_is_returned(self) -> None:
        class SampleBrandScraper(BaseScraper):
            pass

        module = SimpleNamespace(SampleBrandScraper=SampleBrandScraper)
        with patch("scrapers.registry.import_module", return_value=module):
            result = get_scraper_class("sample_brand")

        self.assertIs(result, SampleBrandScraper)

    def test_missing_brand_module_uses_configured_base_scraper_fallback(self) -> None:
        module_name = "scrapers.configured_brand_scraper"
        missing = ModuleNotFoundError(
            f"No module named '{module_name}'", name=module_name
        )
        with patch("scrapers.registry.import_module", side_effect=missing):
            result = get_scraper_class("configured_brand")

        self.assertIs(result, BaseScraper)

    def test_missing_dependency_inside_brand_module_is_not_hidden(self) -> None:
        missing = ModuleNotFoundError(
            "No module named 'site_dependency'", name="site_dependency"
        )
        with patch("scrapers.registry.import_module", side_effect=missing):
            with self.assertRaises(ModuleNotFoundError) as raised:
                get_scraper_class("broken_brand")

        self.assertIs(raised.exception, missing)

    def test_plain_import_error_inside_brand_module_is_not_hidden(self) -> None:
        original = ImportError("cannot import name 'Widget'")
        with patch("scrapers.registry.import_module", side_effect=original):
            with self.assertRaises(ImportError) as raised:
                get_scraper_class("broken_brand")

        self.assertIs(raised.exception, original)

    def test_existing_module_must_expose_conventionally_named_class(self) -> None:
        with patch(
            "scrapers.registry.import_module", return_value=SimpleNamespace()
        ):
            with self.assertRaisesRegex(ImportError, "SampleBrandScraper"):
                get_scraper_class("sample_brand")

    def test_scraper_class_must_inherit_base_scraper(self) -> None:
        class SampleBrandScraper:
            pass

        module = SimpleNamespace(SampleBrandScraper=SampleBrandScraper)
        with patch("scrapers.registry.import_module", return_value=module):
            with self.assertRaisesRegex(TypeError, "BaseScraper"):
                get_scraper_class("sample_brand")

    def test_scraper_key_must_be_a_safe_identifier(self) -> None:
        for scraper_key in ("../sample", "sample-brand", "Sample", "class", 123):
            with self.subTest(scraper_key=scraper_key):
                with self.assertRaisesRegex(ValueError, "식별자"):
                    get_scraper_class(scraper_key)


if __name__ == "__main__":
    unittest.main()
