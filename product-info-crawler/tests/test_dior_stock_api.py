import unittest
from unittest.mock import MagicMock, call, patch

import requests

from utils.dior_stock_api import (
    DiorAPIError,
    DiorGraphQLError,
    DiorProductNotFoundError,
    _post,
    fetch_product_detail,
    fetch_stores_with_stock_via_driver,
)


def _response(payload=None, *, request_error=None):
    response = MagicMock()
    if request_error is None:
        response.raise_for_status.return_value = None
    else:
        response.raise_for_status.side_effect = request_error
    response.json.return_value = payload
    return response


class DiorPostTest(unittest.TestCase):
    @patch("utils.dior_stock_api.time.sleep")
    @patch("utils.dior_stock_api.requests.post")
    def test_connection_errors_retry_with_bounded_exponential_backoff(
        self, post, sleep
    ) -> None:
        post.side_effect = [
            requests.ConnectionError("network down"),
            requests.Timeout("slow"),
            _response({"data": {"product": {"variations": []}}}),
        ]

        result = _post("Operation", {"id": "A"}, "query")

        self.assertIn("data", result)
        self.assertEqual(post.call_count, 3)
        self.assertEqual(sleep.call_args_list, [call(0.5), call(1.0)])

    @patch("utils.dior_stock_api.time.sleep")
    @patch("utils.dior_stock_api.requests.post")
    def test_retry_stops_after_three_attempts(self, post, sleep) -> None:
        post.side_effect = requests.Timeout("slow")

        with self.assertRaisesRegex(DiorAPIError, "API 요청 실패"):
            _post("Operation", {"id": "A"}, "query")

        self.assertEqual(post.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    @patch("utils.dior_stock_api.time.sleep")
    @patch("utils.dior_stock_api.requests.post")
    def test_non_retryable_http_error_fails_immediately(self, post, sleep) -> None:
        http_response = MagicMock(status_code=404)
        error = requests.HTTPError("404", response=http_response)
        post.return_value = _response(request_error=error)

        with self.assertRaisesRegex(DiorAPIError, "API 요청 실패"):
            _post("Operation", {"id": "A"}, "query")

        self.assertEqual(post.call_count, 1)
        sleep.assert_not_called()

    @patch("utils.dior_stock_api.time.sleep")
    @patch("utils.dior_stock_api.requests.post")
    def test_graphql_errors_are_not_returned_as_data(self, post, sleep) -> None:
        post.return_value = _response({
            "errors": [{
                "message": "Unknown product",
                "extensions": {"code": "BAD_USER_INPUT"},
            }],
            "data": {"product": None},
        })

        with self.assertRaisesRegex(DiorGraphQLError, "Unknown product"):
            _post("Operation", {"id": "BAD"}, "query")

        self.assertEqual(post.call_count, 1)
        sleep.assert_not_called()

    @patch("utils.dior_stock_api.time.sleep")
    @patch("utils.dior_stock_api.requests.post")
    def test_transient_graphql_error_is_retried(self, post, sleep) -> None:
        post.side_effect = [
            _response({
                "errors": [{
                    "message": "Service unavailable",
                    "extensions": {"code": "SERVICE_UNAVAILABLE"},
                }]
            }),
            _response({"data": {"product": {"variations": []}}}),
        ]

        result = _post("Operation", {"id": "A"}, "query")

        self.assertEqual(result["data"]["product"]["variations"], [])
        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(0.5)

    @patch("utils.dior_stock_api.time.sleep")
    @patch("utils.dior_stock_api.requests.post")
    def test_invalid_json_is_retried_but_never_silently_accepted(self, post, sleep) -> None:
        bad = _response()
        bad.json.side_effect = ValueError("not json")
        post.side_effect = [bad, _response({"data": {"product": {"variations": []}}})]

        result = _post("Operation", {"id": "A"}, "query")

        self.assertIn("data", result)
        sleep.assert_called_once_with(0.5)


class DiorStockParsingTest(unittest.TestCase):
    @patch("utils.dior_stock_api._post")
    def test_stock_parser_returns_unique_truthy_boutiques(self, post) -> None:
        post.return_value = {"data": {"product": {"variations": [
            {"boutiqueStocks": [
                {"status": True, "boutique": {"name": "서울점"}},
                {"status": False, "boutique": {"name": "부산점"}},
            ]},
            {"boutiqueStocks": [
                {"status": "AVAILABLE", "boutique": {"name": "서울점"}},
                {"status": 1, "boutique": {"name": "대구점"}},
            ]},
        ]}}}

        stores = fetch_stores_with_stock_via_driver(object(), "REF")

        self.assertEqual(stores, ["서울점", "대구점"])

    @patch("utils.dior_stock_api._post")
    def test_empty_variations_is_a_valid_no_stock_result(self, post) -> None:
        post.return_value = {"data": {"product": {"variations": []}}}

        self.assertEqual(fetch_stores_with_stock_via_driver(None, "REF"), [])

    @patch("utils.dior_stock_api._post")
    def test_missing_stock_product_is_an_api_error_not_no_stock(self, post) -> None:
        post.return_value = {"data": {"product": None}}

        with self.assertRaisesRegex(DiorProductNotFoundError, "REF"):
            fetch_stores_with_stock_via_driver(None, "REF")

    @patch("utils.dior_stock_api._post")
    def test_missing_detail_product_uses_same_typed_api_error(self, post) -> None:
        post.return_value = {"data": {}}

        with self.assertRaises(DiorProductNotFoundError):
            fetch_product_detail("REF")

    @patch("utils.dior_stock_api._post")
    def test_malformed_variations_is_an_api_error(self, post) -> None:
        post.return_value = {"data": {"product": {"variations": "bad"}}}

        with self.assertRaisesRegex(DiorAPIError, "응답 형식 오류"):
            fetch_stores_with_stock_via_driver(None, "REF")

    @patch("utils.dior_stock_api._post")
    def test_unknown_stock_status_is_an_api_error_not_no_stock(self, post) -> None:
        post.return_value = {"data": {"product": {"variations": [{
            "boutiqueStocks": [{
                "status": "NEW_VENDOR_STATUS",
                "boutique": {"name": "서울점"},
            }]
        }]}}}

        with self.assertRaisesRegex(DiorAPIError, "알 수 없는 재고 상태"):
            fetch_stores_with_stock_via_driver(None, "REF")


class DiorDetailParsingTest(unittest.TestCase):
    @patch("utils.dior_stock_api._post")
    def test_detail_fields_are_parsed_without_browser(self, post) -> None:
        post.return_value = {"data": {"product": {
            "subtitle": "블랙",
            "description": "설명",
            "sizeAndFit": "크기: 20 x 10 cm\n두 번째 줄",
            "characteristics": ["장식: 골드", "주요 소재: 송아지 가죽"],
            "variations": [
                {"sizeLabel": "U"},
                {"sizeLabel": "S"},
                {"title": "M"},
                {"sizeLabel": "S"},
            ],
        }}}

        detail = fetch_product_detail("REF")

        self.assertEqual(detail, {
            "description": "설명",
            "sizes": "S, M",
            "material": "송아지 가죽",
            "colors": "블랙",
        })

    @patch("utils.dior_stock_api._post")
    def test_one_size_product_falls_back_to_first_dimension_line(self, post) -> None:
        post.return_value = {"data": {"product": {
            "subtitle": "",
            "description": "",
            "sizeAndFit": "크기: 20 x 10 cm / 7.8 x 3.9 인치\n기타",
            "characteristics": [],
            "variations": [{"sizeLabel": "TU"}],
        }}}

        detail = fetch_product_detail("REF")

        self.assertEqual(detail["sizes"], "20 x 10 cm")


if __name__ == "__main__":
    unittest.main()
