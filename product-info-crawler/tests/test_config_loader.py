import json
import tempfile
import unittest
from pathlib import Path

from utils.config_loader import (
    ConfigError,
    discover_brand_configs,
    discover_brand_configs_with_errors,
    load_brand_config,
)


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def valid_payload(include_google_sheets: bool = True) -> dict:
    payload = {
        "brand": {
            "id": "sample",
            "display_name": "Sample",
            "scraper": "sample",
        },
        "selectors": {
            "product_card": ".card",
            "name": ".name",
            "price": ".price",
            "link": "a",
            "colors": "",
        },
        "detail_selectors": {
            "description": ".description",
            "images": "",
        },
        "reference": {
            "source": "regex",
            "target": "url",
            "pattern": r"/products/([A-Z0-9]+)$",
        },
        "scraping_settings": {
            "headless": False,
            "fetch_detail": True,
            "download_images": False,
            "process_images": False,
            "scroll_pause_time": 0,
            "inter_category_delay_sec": 1.5,
            "detail_page_delay_sec": 0,
            "initial_wait_sec": 10,
            "max_scroll_seconds": 60.0,
            "max_products_per_category": 0,
            "max_placeholder_retries": 3,
            "max_scroll_loops": 20,
            "max_pages": 10,
            "detail_checkpoint_interval": 5,
            "popup_selectors": [".close"],
            "popup_xpaths": [],
        },
        "categories": {
            "bags": "https://example.com/bags",
        },
    }
    if include_google_sheets:
        payload["google_sheets"] = {
            "service_account_file": "credentials/service_account.json",
            "spreadsheet_name": "테스트 시트",
        }
    return payload


class ConfigLoaderTest(unittest.TestCase):
    def _load(
        self,
        payload: dict,
        *,
        validate_credentials: bool = False,
        create_credentials: bool = False,
    ) -> dict:
        with tempfile.TemporaryDirectory() as temp_dir:
            project_root = Path(temp_dir)
            config_path = project_root / "sample.json"
            if create_credentials:
                credentials_dir = project_root / "credentials"
                credentials_dir.mkdir()
                (credentials_dir / "service_account.json").write_text(
                    "{}", encoding="utf-8"
                )
            write_json(config_path, payload)
            return load_brand_config(
                config_path,
                project_root,
                validate_credentials=validate_credentials,
            )

    def assert_invalid(self, payload: dict, message_part: str) -> None:
        with self.assertRaisesRegex(ConfigError, message_part):
            self._load(payload)

    def test_load_brand_config_resolves_relative_service_account_path(self) -> None:
        config = self._load(valid_payload())

        self.assertTrue(
            Path(config["google_sheets"]["service_account_file"]).is_absolute()
        )
        self.assertTrue(
            config["google_sheets"]["service_account_file"].endswith(
                str(Path("credentials") / "service_account.json")
            )
        )

    def test_excel_only_config_does_not_require_google_sheets(self) -> None:
        config = self._load(valid_payload(include_google_sheets=False))

        self.assertNotIn("google_sheets", config)

    def test_google_sheets_section_is_only_required_when_credentials_are_validated(
        self,
    ) -> None:
        payload = valid_payload(include_google_sheets=False)

        with self.assertRaisesRegex(ConfigError, "google_sheets"):
            self._load(payload, validate_credentials=True)

    def test_google_sheets_keys_are_ignored_for_excel_only_operation(self) -> None:
        payload = valid_payload()
        payload["google_sheets"] = {"unrelated": True}

        config = self._load(payload)

        self.assertEqual(config["google_sheets"], {"unrelated": True})

    def test_google_sheets_keys_and_credential_file_are_validated_on_request(
        self,
    ) -> None:
        incomplete = valid_payload()
        incomplete["google_sheets"].pop("spreadsheet_name")
        with self.assertRaisesRegex(ConfigError, "spreadsheet_name"):
            self._load(incomplete, validate_credentials=True)

        with self.assertRaisesRegex(ConfigError, "서비스 계정 키 파일"):
            self._load(valid_payload(), validate_credentials=True)

        config = self._load(
            valid_payload(), validate_credentials=True, create_credentials=True
        )
        self.assertTrue(
            Path(config["google_sheets"]["service_account_file"]).is_absolute()
        )

    def test_brand_id_and_scraper_must_be_safe_identifiers(self) -> None:
        cases = (
            ("id", "../sample"),
            ("id", "Sample"),
            ("scraper", "sample-brand"),
            ("scraper", "class"),
            ("scraper", 123),
        )
        for field, value in cases:
            with self.subTest(field=field, value=value):
                payload = valid_payload()
                payload["brand"][field] = value
                self.assert_invalid(payload, rf"brand.*{field}")

    def test_categories_must_be_a_non_empty_mapping(self) -> None:
        for categories in ({}, [], "https://example.com"):
            with self.subTest(categories=categories):
                payload = valid_payload()
                payload["categories"] = categories
                self.assert_invalid(payload, "categories")

    def test_category_urls_must_be_absolute_http_or_https_urls(self) -> None:
        invalid_urls = (
            "ftp://example.com/bags",
            "/bags",
            "javascript:alert(1)",
            "https:///bags",
            "https://exa mple.com/bags",
            "https://example.com:not-a-port/bags",
            123,
        )
        for url in invalid_urls:
            with self.subTest(url=url):
                payload = valid_payload()
                payload["categories"] = {"bags": url}
                self.assert_invalid(payload, "categories.*URL")

        for url in ("http://example.com/bags", "https://example.com/bags"):
            with self.subTest(url=url):
                payload = valid_payload()
                payload["categories"] = {"bags": url}
                self._load(payload)

    def test_category_names_cannot_collide_after_excel_sanitization(self) -> None:
        payload = valid_payload()
        payload["categories"] = {
            "Shoes/Woman": "https://example.com/shoes",
            "shoes:woman": "https://example.com/other-shoes",
        }

        self.assert_invalid(payload, "Excel 시트 이름.*충돌")

    def test_required_and_optional_selectors_must_be_strings(self) -> None:
        payload = valid_payload()
        payload["selectors"]["name"] = 42
        self.assert_invalid(payload, "selectors.*name")

        payload = valid_payload()
        payload["selectors"]["name"] = "  "
        self.assert_invalid(payload, "selectors.*name")

        payload = valid_payload()
        payload["selectors"]["colors"] = [".color"]
        self.assert_invalid(payload, "selectors.*colors")

        payload = valid_payload()
        payload["detail_selectors"]["images"] = None
        self.assert_invalid(payload, "detail_selectors.*images")

    def test_css_selectors_are_compiled_during_validation(self) -> None:
        for section, key in (
            ("selectors", "product_card"),
            ("detail_selectors", "description"),
        ):
            with self.subTest(section=section, key=key):
                payload = valid_payload()
                payload[section][key] = "[unterminated"
                self.assert_invalid(payload, rf"{section}.*{key}.*CSS")

        payload = valid_payload()
        payload["scraping_settings"]["popup_selectors"] = ["button", "[bad"]
        self.assert_invalid(payload, "popup_selectors.*CSS")

    def test_reference_enums_and_attribute_list_are_validated(self) -> None:
        payload = valid_payload()
        payload["reference"]["source"] = "xpath"
        self.assert_invalid(payload, "reference.*source")

        payload = valid_payload()
        payload["reference"]["target"] = "html"
        self.assert_invalid(payload, "reference.*target")

        payload = valid_payload()
        payload["reference"] = {"source": "attr", "attrs": [""]}
        self.assert_invalid(payload, "reference.*attrs")

        payload = valid_payload()
        payload["reference"] = {"source": "attr", "target": "html"}
        self.assert_invalid(payload, "reference.*target")

    def test_reference_regex_is_compiled_during_validation(self) -> None:
        payload = valid_payload()
        payload["reference"]["pattern"] = "([unterminated"

        self.assert_invalid(payload, "reference.*pattern.*정규식")

    def test_boolean_scraping_settings_reject_truthy_strings_and_numbers(
        self,
    ) -> None:
        for key in ("headless", "fetch_detail", "download_images", "process_images"):
            for value in ("false", 0, 1):
                with self.subTest(key=key, value=value):
                    payload = valid_payload()
                    payload["scraping_settings"][key] = value
                    self.assert_invalid(payload, rf"scraping_settings\.{key}")

    def test_scraping_setting_numeric_ranges_are_validated(self) -> None:
        invalid_values = {
            "scroll_pause_time": -0.1,
            "inter_category_delay_sec": -1,
            "detail_page_delay_sec": -1,
            "initial_wait_sec": 0,
            "max_scroll_seconds": 0,
            "page_load_timeout_sec": 0,
            "script_timeout_sec": 0,
            "max_products_per_category": -1,
            "max_placeholder_retries": -1,
            "max_scroll_loops": 0,
            "max_pages": 0,
            "detail_checkpoint_interval": 0,
        }
        for key, value in invalid_values.items():
            with self.subTest(key=key, value=value):
                payload = valid_payload()
                payload["scraping_settings"][key] = value
                self.assert_invalid(payload, rf"scraping_settings\.{key}")

        payload = valid_payload()
        payload["scraping_settings"]["max_scroll_loops"] = 2.5
        self.assert_invalid(payload, "max_scroll_loops")

        payload = valid_payload()
        payload["scraping_settings"]["max_scroll_seconds"] = float("inf")
        self.assert_invalid(payload, "max_scroll_seconds")

    def test_popup_selectors_and_xpaths_are_string_lists(self) -> None:
        payload = valid_payload()
        payload["scraping_settings"]["popup_selectors"] = ".close"
        self.assert_invalid(payload, "popup_selectors")

        payload = valid_payload()
        payload["scraping_settings"]["popup_xpaths"] = ["//button", 1]
        self.assert_invalid(payload, "popup_xpaths")

    def test_all_repository_brand_configs_pass_validation(self) -> None:
        project_root = Path(__file__).resolve().parents[1]
        summaries, errors = discover_brand_configs_with_errors(
            project_root / "config", project_root
        )

        self.assertGreater(len(summaries), 0)
        self.assertEqual(errors, [])


class BrandConfigDiscoveryTest(unittest.TestCase):
    def _write_brand(
        self,
        config_dir: Path,
        filename: str,
        brand_id: str,
        *,
        display_name: str | None = None,
    ) -> None:
        payload = valid_payload()
        payload["brand"] = {
            "id": brand_id,
            "display_name": display_name or f"Brand {brand_id}",
            "scraper": brand_id,
        }
        write_json(config_dir / filename, payload)

    def test_discover_brand_configs_returns_sorted_brand_summaries(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            project_root = Path(temp_dir)
            config_dir = project_root / "config"
            config_dir.mkdir()
            self._write_brand(config_dir, "b_brand.json", "b_brand")
            self._write_brand(config_dir, "a_brand.json", "a_brand")
            (config_dir / "_template.json").write_text("not json", encoding="utf-8")

            brands = discover_brand_configs(config_dir, project_root)

            self.assertEqual([brand.brand_id for brand in brands], ["a_brand", "b_brand"])

    def test_discover_brand_configs_rejects_duplicate_brand_id(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            project_root = Path(temp_dir)
            config_dir = project_root / "config"
            config_dir.mkdir()
            self._write_brand(config_dir, "brand_one.json", "duplicate")
            self._write_brand(config_dir, "brand_two.json", "duplicate")

            with self.assertRaisesRegex(ConfigError, "중복된 brand.id"):
                discover_brand_configs(config_dir, project_root)

    def test_discovery_rejects_sanitized_excel_filename_collision(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            project_root = Path(temp_dir)
            config_dir = project_root / "config"
            config_dir.mkdir()
            self._write_brand(
                config_dir,
                "one.json",
                "brand_one",
                display_name="A/B",
            )
            self._write_brand(
                config_dir,
                "two.json",
                "brand_two",
                display_name="A?B",
            )

            summaries, errors = discover_brand_configs_with_errors(
                config_dir, project_root
            )

            self.assertEqual([summary.brand_id for summary in summaries], ["brand_one"])
            self.assertEqual(len(errors), 1)
            self.assertIn("출력 파일명", errors[0].message)

    def test_discovery_rejects_product_and_stock_filename_collision(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            project_root = Path(temp_dir)
            config_dir = project_root / "config"
            config_dir.mkdir()
            self._write_brand(
                config_dir,
                "dior.json",
                "dior",
                display_name="Dior",
            )
            self._write_brand(
                config_dir,
                "dior_stock.json",
                "dior_stock",
                display_name="Dior_stock",
            )

            summaries, errors = discover_brand_configs_with_errors(
                config_dir, project_root
            )

            self.assertEqual([summary.brand_id for summary in summaries], ["dior"])
            self.assertEqual(len(errors), 1)
            self.assertIn("Dior_stock.xlsx", errors[0].message)

    def test_resilient_discovery_returns_valid_brands_and_per_file_errors(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            project_root = Path(temp_dir)
            config_dir = project_root / "config"
            config_dir.mkdir()
            self._write_brand(config_dir, "a_valid.json", "valid")

            invalid = valid_payload()
            invalid["categories"] = {"bags": "ftp://example.com/bags"}
            write_json(config_dir / "b_invalid.json", invalid)
            self._write_brand(config_dir, "c_duplicate.json", "valid")

            summaries, errors = discover_brand_configs_with_errors(
                config_dir, project_root
            )

            self.assertEqual([summary.brand_id for summary in summaries], ["valid"])
            self.assertEqual(
                [error.config_path.name for error in errors],
                ["b_invalid.json", "c_duplicate.json"],
            )
            self.assertIn("http", errors[0].message)
            self.assertIn("중복된 brand.id", errors[1].message)
            self.assertTrue(str(errors[0]).startswith("b_invalid.json:"))

    def test_strict_discovery_rejects_empty_directory_but_resilient_api_is_empty(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            project_root = Path(temp_dir)
            config_dir = project_root / "config"
            config_dir.mkdir()

            self.assertEqual(
                discover_brand_configs_with_errors(config_dir, project_root), ([], [])
            )
            with self.assertRaisesRegex(ConfigError, "브랜드 설정 파일"):
                discover_brand_configs(config_dir, project_root)


if __name__ == "__main__":
    unittest.main()
