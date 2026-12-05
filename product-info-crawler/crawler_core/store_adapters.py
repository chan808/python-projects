from __future__ import annotations


class CategoryPrefixStore:
    """Add a stable prefix to category names without coupling the runner to a sink.

    Google Sheets historically uses ``Brand : Category`` worksheet names while
    Excel uses the plain category. This adapter preserves that external contract
    while both stores expose the same API to ``CrawlRunner``.
    """

    def __init__(self, store, prefix: str):
        self.store = store
        self.prefix = str(prefix).strip()

    @property
    def output_location(self) -> str:
        return self.store.output_location

    def _name(self, category_name: str) -> str:
        return f"{self.prefix} : {category_name}" if self.prefix else str(category_name)

    def load_category(self, category_name: str):
        return self.store.load_category(self._name(category_name))

    def save_category(self, category_name: str, products, mode, **kwargs):
        return self.store.save_category(self._name(category_name), products, mode, **kwargs)
