import json
import keyword
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from utils.excel_helper import sanitize_excel_file_name, sanitize_excel_sheet_name


class ConfigError(Exception):
    """A configuration cannot be used safely by the crawler."""


@dataclass(frozen=True)
class BrandConfigSummary:
    brand_id: str
    display_name: str
    scraper_key: str
    config_path: Path


@dataclass(frozen=True)
class BrandConfigDiscoveryError:
    """An error isolated to one file during brand discovery."""

    config_path: Path
    message: str

    def __str__(self) -> str:
        return f"{self.config_path.name}: {self.message}"


# google_sheets is deliberately not required here. Excel-only users should not
# need Google credentials (or even a google_sheets section) to start the app.
REQUIRED_TOP_LEVEL_KEYS = ("brand", "selectors", "categories")
REQUIRED_BRAND_KEYS = ("id", "display_name", "scraper")
REQUIRED_GOOGLE_SHEETS_KEYS = ("service_account_file", "spreadsheet_name")
REQUIRED_SELECTOR_KEYS = ("product_card", "name", "price", "link")

_IDENTIFIER_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
_REFERENCE_SOURCES = {"attr", "regex"}
_REFERENCE_TARGETS = {"url", "card", "any"}

_BOOLEAN_SETTINGS = {
    "headless",
    "fetch_detail",
    "download_images",
    "process_images",
}
_NON_NEGATIVE_NUMBER_SETTINGS = {
    "scroll_pause_time",
    "inter_category_delay_sec",
    "detail_page_delay_sec",
}
_POSITIVE_NUMBER_SETTINGS = {
    "initial_wait_sec",
    "max_scroll_seconds",
    "page_load_timeout_sec",
    "script_timeout_sec",
}
_NON_NEGATIVE_INTEGER_SETTINGS = {
    "max_products_per_category",
    "max_placeholder_retries",
}
_POSITIVE_INTEGER_SETTINGS = {
    "max_scroll_loops",
    "max_pages",
    "detail_checkpoint_interval",
}
_STRING_LIST_SETTINGS = {"popup_selectors", "popup_xpaths"}


def _validate_required_keys(
    section: Mapping[str, Any], required_keys: Tuple[str, ...], section_name: str
) -> None:
    missing_keys = [
        key
        for key in required_keys
        if key not in section
        or not isinstance(section[key], str)
        or not section[key].strip()
    ]
    if missing_keys:
        missing = ", ".join(missing_keys)
        raise ConfigError(f"{section_name} 필수 문자열 키가 비어 있습니다: {missing}")


def _validate_identifier(value: str, field_name: str) -> None:
    if not _IDENTIFIER_PATTERN.fullmatch(value) or keyword.iskeyword(value):
        raise ConfigError(
            f"{field_name}는 영문 소문자로 시작하고 영문 소문자, 숫자, 밑줄만 "
            f"사용하는 식별자여야 합니다: {value!r}"
        )


def _validate_selectors(config: Dict[str, Any]) -> None:
    selectors = config["selectors"]
    if not isinstance(selectors, dict):
        raise ConfigError("selectors는 객체여야 합니다.")

    _validate_required_keys(selectors, REQUIRED_SELECTOR_KEYS, "selectors")
    for selector_name, selector in selectors.items():
        if not isinstance(selector, str):
            raise ConfigError(f"selectors.{selector_name}는 문자열이어야 합니다.")
        _validate_css_selector(selector, f"selectors.{selector_name}")

    if "detail_selectors" not in config:
        return

    detail_selectors = config["detail_selectors"]
    if not isinstance(detail_selectors, dict):
        raise ConfigError("detail_selectors는 객체여야 합니다.")
    for selector_name, selector in detail_selectors.items():
        if not isinstance(selector, str):
            raise ConfigError(f"detail_selectors.{selector_name}는 문자열이어야 합니다.")
        _validate_css_selector(selector, f"detail_selectors.{selector_name}")


def _validate_css_selector(selector: str, field_name: str) -> None:
    """Compile non-empty CSS selectors before a crawl can start."""

    if not selector.strip():
        return
    try:
        BeautifulSoup("", "html.parser").select(selector)
    except Exception as exc:
        raise ConfigError(
            f"{field_name} CSS 선택자가 올바르지 않습니다: {exc}"
        ) from exc


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    # math.isfinite() converts integers to float and can overflow on a very
    # large (but otherwise valid) JSON integer.
    return isinstance(value, int) or math.isfinite(value)


def _validate_scraping_settings(config: Dict[str, Any]) -> None:
    if "scraping_settings" not in config:
        return

    settings = config["scraping_settings"]
    if not isinstance(settings, dict):
        raise ConfigError("scraping_settings는 객체여야 합니다.")

    for key in _BOOLEAN_SETTINGS:
        if key in settings and not isinstance(settings[key], bool):
            raise ConfigError(f"scraping_settings.{key}는 true 또는 false여야 합니다.")

    for key in _NON_NEGATIVE_NUMBER_SETTINGS:
        if key in settings and (
            not _is_finite_number(settings[key]) or settings[key] < 0
        ):
            raise ConfigError(f"scraping_settings.{key}는 0 이상의 숫자여야 합니다.")

    for key in _POSITIVE_NUMBER_SETTINGS:
        if key in settings and (
            not _is_finite_number(settings[key]) or settings[key] <= 0
        ):
            raise ConfigError(f"scraping_settings.{key}는 0보다 큰 숫자여야 합니다.")

    for key in _NON_NEGATIVE_INTEGER_SETTINGS:
        if key in settings and (
            not isinstance(settings[key], int)
            or isinstance(settings[key], bool)
            or settings[key] < 0
        ):
            raise ConfigError(f"scraping_settings.{key}는 0 이상의 정수여야 합니다.")

    for key in _POSITIVE_INTEGER_SETTINGS:
        if key in settings and (
            not isinstance(settings[key], int)
            or isinstance(settings[key], bool)
            or settings[key] <= 0
        ):
            raise ConfigError(f"scraping_settings.{key}는 0보다 큰 정수여야 합니다.")

    for key in _STRING_LIST_SETTINGS:
        if key not in settings:
            continue
        values = settings[key]
        if not isinstance(values, list) or any(
            not isinstance(value, str) or not value.strip() for value in values
        ):
            raise ConfigError(
                f"scraping_settings.{key}는 비어 있지 않은 문자열의 배열이어야 합니다."
            )
        if key == "popup_selectors":
            for index, selector in enumerate(values):
                _validate_css_selector(
                    selector,
                    f"scraping_settings.popup_selectors[{index}]",
                )


def _validate_reference(config: Dict[str, Any]) -> None:
    reference = config.get("reference")
    if reference is None:
        return
    if not isinstance(reference, dict):
        raise ConfigError("reference는 객체 또는 null이어야 합니다.")
    if not reference:
        return

    source = reference.get("source")
    if not isinstance(source, str) or source not in _REFERENCE_SOURCES:
        choices = ", ".join(sorted(_REFERENCE_SOURCES))
        raise ConfigError(f"reference.source는 다음 중 하나여야 합니다: {choices}")

    if "attrs" in reference:
        attrs = reference["attrs"]
        if not isinstance(attrs, list) or not attrs or any(
            not isinstance(attr, str) or not attr.strip() for attr in attrs
        ):
            raise ConfigError("reference.attrs는 비어 있지 않은 문자열의 배열이어야 합니다.")

    target = reference.get("target", "url")
    if not isinstance(target, str) or target not in _REFERENCE_TARGETS:
        choices = ", ".join(sorted(_REFERENCE_TARGETS))
        raise ConfigError(f"reference.target은 다음 중 하나여야 합니다: {choices}")

    if source == "attr":
        return

    pattern = reference.get("pattern")
    if not isinstance(pattern, str) or not pattern:
        raise ConfigError("reference.pattern은 비어 있지 않은 문자열이어야 합니다.")
    try:
        re.compile(pattern)
    except re.error as exc:
        raise ConfigError(f"reference.pattern 정규식이 잘못되었습니다: {exc}") from exc


def _validate_categories(categories: Any) -> None:
    if not isinstance(categories, dict) or not categories:
        raise ConfigError("categories에는 최소 1개 이상의 카테고리 URL이 필요합니다.")

    seen_sheet_names: Dict[str, str] = {}
    for category_name, url in categories.items():
        if not isinstance(category_name, str) or not category_name.strip():
            raise ConfigError("categories의 카테고리 이름은 비어 있지 않은 문자열이어야 합니다.")
        if not isinstance(url, str) or not url.strip():
            raise ConfigError(f"categories.{category_name} URL이 비어 있습니다.")

        try:
            parsed = urlsplit(url.strip())
            # Accessing hostname/port also rejects malformed brackets and
            # non-numeric ports that urlsplit itself accepts lazily.
            hostname = parsed.hostname
            parsed.port
            valid_url = bool(
                parsed.scheme.lower() in {"http", "https"}
                and bool(parsed.netloc)
                and bool(hostname)
                and not any(character.isspace() for character in url)
            )
        except ValueError:
            valid_url = False
        if not valid_url:
            raise ConfigError(
                f"categories.{category_name} URL은 http 또는 https 절대 URL이어야 합니다: {url!r}"
            )

        sheet_name = sanitize_excel_sheet_name(category_name)
        collision_key = sheet_name.casefold()
        previous_name = seen_sheet_names.get(collision_key)
        if previous_name is not None:
            raise ConfigError(
                "Excel 시트 이름 정리 후 충돌하는 카테고리가 있습니다: "
                f"{previous_name!r}, {category_name!r} -> {sheet_name!r}"
            )
        seen_sheet_names[collision_key] = category_name


def _resolve_service_account_path(raw_path: str, project_root: Path) -> Path:
    service_account_path = Path(raw_path)
    if not service_account_path.is_absolute():
        service_account_path = project_root / service_account_path
    return service_account_path


def _configure_google_sheets(
    config: Dict[str, Any], project_root: Path, validate_credentials: bool
) -> None:
    google_sheets = config.get("google_sheets")

    if validate_credentials:
        if not isinstance(google_sheets, dict):
            raise ConfigError("Google Sheets 사용 시 google_sheets는 객체여야 합니다.")
        _validate_required_keys(
            google_sheets, REQUIRED_GOOGLE_SHEETS_KEYS, "google_sheets"
        )

        service_account_path = _resolve_service_account_path(
            google_sheets["service_account_file"], project_root
        )
        if not service_account_path.is_file():
            raise ConfigError(f"서비스 계정 키 파일이 없습니다: {service_account_path}")
        google_sheets["service_account_file"] = str(service_account_path)
        return

    # Preserve the old normalization behavior when a complete optional section
    # is present, without making that section relevant to Excel-only operation.
    if isinstance(google_sheets, dict):
        raw_path = google_sheets.get("service_account_file")
        if isinstance(raw_path, str) and raw_path.strip():
            google_sheets["service_account_file"] = str(
                _resolve_service_account_path(raw_path, project_root)
            )


def load_brand_config(
    config_path: Path, project_root: Path, validate_credentials: bool = False
) -> dict:
    if not config_path.is_file():
        raise ConfigError(f"설정 파일이 없습니다: {config_path.name}")

    try:
        with config_path.open("r", encoding="utf-8") as file:
            config = json.load(file)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"JSON 형식이 잘못되었습니다: {exc}") from exc
    except (OSError, UnicodeError) as exc:
        raise ConfigError(f"설정 파일을 읽을 수 없습니다: {exc}") from exc

    if not isinstance(config, dict):
        raise ConfigError("설정 파일의 최상위 값은 객체여야 합니다.")

    missing_sections = [key for key in REQUIRED_TOP_LEVEL_KEYS if key not in config]
    if missing_sections:
        raise ConfigError(f"config 필수 키가 없습니다: {', '.join(missing_sections)}")

    brand_config = config["brand"]
    if not isinstance(brand_config, dict):
        raise ConfigError("brand는 객체여야 합니다.")
    _validate_required_keys(brand_config, REQUIRED_BRAND_KEYS, "brand")
    _validate_identifier(brand_config["id"], "brand.id")
    _validate_identifier(brand_config["scraper"], "brand.scraper")

    _validate_selectors(config)
    _validate_categories(config["categories"])
    _validate_reference(config)
    _validate_scraping_settings(config)
    _configure_google_sheets(config, Path(project_root), validate_credentials)

    return config


def discover_brand_configs_with_errors(
    config_dir: Path, project_root: Path
) -> Tuple[List[BrandConfigSummary], List[BrandConfigDiscoveryError]]:
    """Discover usable brands while isolating errors to individual files.

    A malformed brand is reported in the second return value and does not hide
    otherwise usable brands. Directory-level failures remain exceptions because
    there is no meaningful discovery operation to continue in that case.
    """

    if not config_dir.is_dir():
        raise ConfigError(f"config 디렉터리가 없습니다: {config_dir}")

    brand_summaries: List[BrandConfigSummary] = []
    errors: List[BrandConfigDiscoveryError] = []
    seen_brand_ids: Dict[str, Path] = {}
    seen_excel_outputs: Dict[str, Tuple[Path, str]] = {}

    for config_path in sorted(config_dir.glob("*.json")):
        if config_path.name.startswith("_"):  # _template.json 등 브랜드가 아닌 파일
            continue

        try:
            config = load_brand_config(config_path, project_root)
            brand = config["brand"]
            brand_id = brand["id"]
            collision_key = brand_id.casefold()

            if collision_key in seen_brand_ids:
                first_path = seen_brand_ids[collision_key]
                raise ConfigError(
                    f"중복된 brand.id가 있습니다: {brand_id} "
                    f"(먼저 발견된 파일: {first_path.name})"
                )

            safe_display_name = sanitize_excel_file_name(brand["display_name"])
            output_names = (
                f"{safe_display_name}.xlsx",
                f"{safe_display_name}_stock.xlsx",
            )
            for output_name in output_names:
                output_key = output_name.casefold()
                if output_key in seen_excel_outputs:
                    first_path, first_output_name = seen_excel_outputs[output_key]
                    raise ConfigError(
                        "Excel 출력 파일명이 다른 브랜드와 충돌합니다: "
                        f"{output_name!r} (먼저 발견된 파일: {first_path.name}, "
                        f"출력: {first_output_name!r})"
                    )

            seen_brand_ids[collision_key] = config_path
            for output_name in output_names:
                seen_excel_outputs[output_name.casefold()] = (config_path, output_name)
            brand_summaries.append(
                BrandConfigSummary(
                    brand_id=brand_id,
                    display_name=brand["display_name"],
                    scraper_key=brand["scraper"],
                    config_path=config_path,
                )
            )
        except ConfigError as exc:
            errors.append(
                BrandConfigDiscoveryError(config_path=config_path, message=str(exc))
            )

    return brand_summaries, errors


def discover_brand_configs(
    config_dir: Path, project_root: Path
) -> List[BrandConfigSummary]:
    """Strict, backward-compatible brand discovery.

    New callers that need a resilient UI should use
    :func:`discover_brand_configs_with_errors` instead.
    """

    brand_summaries, errors = discover_brand_configs_with_errors(
        config_dir, project_root
    )

    if errors:
        raise ConfigError(str(errors[0]))
    if not brand_summaries:
        raise ConfigError("config 디렉터리에 브랜드 설정 파일이 없습니다.")

    return brand_summaries
