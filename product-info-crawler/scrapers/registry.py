import keyword
import re
from importlib import import_module

from scrapers.base_scraper import BaseScraper


_SCRAPER_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")


def _snake_to_camel(value: str) -> str:
    return "".join(part.capitalize() for part in value.split("_"))


def get_scraper_class(scraper_key: str) -> type[BaseScraper]:
    if (
        not isinstance(scraper_key, str)
        or not _SCRAPER_KEY_PATTERN.fullmatch(scraper_key)
        or keyword.iskeyword(scraper_key)
    ):
        raise ValueError(f"올바르지 않은 스크래퍼 식별자입니다: {scraper_key!r}")

    module_name = f"scrapers.{scraper_key}_scraper"
    class_name = f"{_snake_to_camel(scraper_key)}Scraper"

    try:
        module = import_module(module_name)
    except ModuleNotFoundError as exc:
        # A brand with ordinary config selectors needs no Python module. Only
        # fall back when the requested module itself is absent. Missing imports
        # *inside* an existing module are real defects and must remain visible.
        if exc.name == module_name:
            return BaseScraper
        raise

    try:
        scraper_class = getattr(module, class_name)
    except AttributeError as exc:
        raise ImportError(f"스크래퍼 클래스를 찾지 못했습니다: {class_name}") from exc

    if not isinstance(scraper_class, type) or not issubclass(
        scraper_class, BaseScraper
    ):
        raise TypeError(f"{class_name}는 BaseScraper를 상속해야 합니다.")

    return scraper_class
