import unittest

from crawler_core.capabilities import get_inventory_provider, inventory_brand_ids


class CapabilitiesTest(unittest.TestCase):
    def test_inventory_provider_metadata(self) -> None:
        self.assertEqual(inventory_brand_ids(), frozenset({"lv", "dior"}))
        self.assertIsNone(get_inventory_provider("lv"))
        self.assertFalse(get_inventory_provider("dior").needs_browser)
        self.assertIsNone(get_inventory_provider("gucci"))


if __name__ == "__main__":
    unittest.main()
