import unittest

from crawler_core.store_adapters import CategoryPrefixStore


class _Store:
    output_location = "sheet"

    def __init__(self):
        self.calls = []

    def load_category(self, name):
        self.calls.append(("load", name))
        return []

    def save_category(self, name, products, mode, **kwargs):
        self.calls.append(("save", name, mode, kwargs))
        return "saved"


class CategoryPrefixStoreTest(unittest.TestCase):
    def test_prefixes_load_and_save_names(self) -> None:
        raw = _Store()
        store = CategoryPrefixStore(raw, "Brand")
        self.assertEqual(store.output_location, "sheet")
        store.load_category("Bags")
        self.assertEqual(store.save_category("Bags", [], "upsert", x=1), "saved")
        self.assertEqual(raw.calls[0], ("load", "Brand : Bags"))
        self.assertEqual(raw.calls[1][1], "Brand : Bags")


if __name__ == "__main__":
    unittest.main()
