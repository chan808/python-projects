import unittest

from crawler_core.models import SchemaMismatchError
from utils.gsheet_helper import ensure_headers


class _Worksheet:
    title = "Products"

    def __init__(self, headers):
        self.headers = list(headers)
        self.updates = []

    def row_values(self, _row):
        return list(self.headers)

    def update(self, range_name, values):
        self.updates.append((range_name, values))


class GoogleSheetHelperTest(unittest.TestCase):
    def test_unknown_header_is_not_overwritten(self) -> None:
        worksheet = _Worksheet(["unknown", "header"])

        with self.assertRaises(SchemaMismatchError):
            ensure_headers(worksheet)

        self.assertEqual(worksheet.updates, [])

    def test_blank_sheet_is_initialized(self) -> None:
        worksheet = _Worksheet([])

        ensure_headers(worksheet)

        self.assertEqual(len(worksheet.updates), 1)


if __name__ == "__main__":
    unittest.main()
