"""Test :mod:`smarter.apps.backoffice.provider.billing.anthropic_costs`: reading Anthropic's cost and usage reports, with a fake api."""

from datetime import date
from decimal import Decimal
from unittest.mock import patch

import httpx

from smarter.apps.backoffice.provider.billing.anthropic_costs import (
    read_anthropic_billing,
)
from smarter.apps.backoffice.provider.billing.base import ProviderBillingError
from smarter.apps.backoffice.provider.tests.base_classes import (
    FakeBillingApi,
    billing_json_response,
    fake_billing_api,
    get_billing_data,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

COSTS = "/v1/organizations/cost_report"
USAGE = "/v1/organizations/usage_report/messages"
API_KEYS = "/v1/organizations/api_keys"
ADMIN_KEY = "sk-ant-admin01-test-not-a-real-key"
PLATFORM_KEY = "sk-ant-api03-R2D-platform-igAA"
START = date(2026, 11, 1)
END = date(2026, 11, 2)


class TestReadAnthropicBilling(SmarterTestBase):
    """What Anthropic billed: costs in cents by day, description and workspace, and each key's tokens."""

    data: dict

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.data = get_billing_data("anthropic_billing.yaml")

    def billing_api(self) -> FakeBillingApi:
        """A fake Anthropic with two pages of costs, one of usage, and two of keys."""
        api = FakeBillingApi()
        api.queue(COSTS, billing_json_response(self.data["cost_page_1"]))
        api.queue(COSTS, billing_json_response(self.data["cost_page_2"]))
        api.queue(USAGE, billing_json_response(self.data["usage_page_1"]))
        api.queue(API_KEYS, billing_json_response(self.data["api_keys_page_1"]))
        api.queue(API_KEYS, billing_json_response(self.data["api_keys_page_2"]))
        return api

    def test_billed_usage(self):
        """Cents become dollars; an amount that is not a number costs nothing."""
        with fake_billing_api(self.billing_api()):
            billed = read_anthropic_billing(ADMIN_KEY, PLATFORM_KEY, START, END)
        self.assertEqual(billed.billed_cost, Decimal("2.00"))
        days = [(day.day, day.cost) for day in billed.days]
        self.assertEqual(days, [(date(2026, 11, 1), 1.505), (date(2026, 11, 2), 0.495)])
        line_items = [(item.name, item.cost) for item in billed.line_items]
        self.assertEqual(
            line_items,
            [
                ("Claude Sonnet Usage - Input Tokens", 1.7),
                ("Claude Sonnet Usage - Output Tokens", 0.3),
                ("Web search", 0.0),
            ],
        )
        projects = [(project.project_id, project.cost) for project in billed.projects]
        self.assertEqual(projects, [("wrkspc_smarter", 1.7), ("", 0.3)])

    def test_api_keys(self):
        """Every input token counts: uncached, cache reads and cache writes; the platform's key is recognized."""
        with fake_billing_api(self.billing_api()):
            billed = read_anthropic_billing(ADMIN_KEY, PLATFORM_KEY, START, END)
        self.assertEqual([api_key.key_id for api_key in billed.api_keys], ["", "apikey_platform"])
        keyless = billed.api_keys[0]
        self.assertEqual((keyless.name, keyless.hint, keyless.project_id), ("", "", ""))
        self.assertEqual((keyless.input_tokens, keyless.output_tokens), (50000, 5000))
        self.assertFalse(keyless.is_platform_key)
        platform = billed.api_keys[1]
        self.assertEqual(platform.name, "Smarter platform")
        self.assertEqual(platform.hint, "sk-ant-api03-R2D...igAA")
        self.assertEqual(platform.project_id, "wrkspc_smarter")
        # the messages usage report counts no requests.
        self.assertEqual(platform.requests, 0)
        self.assertEqual(platform.input_tokens, 1300)
        self.assertEqual(platform.output_tokens, 330)
        self.assertTrue(platform.is_platform_key)

    def test_requests(self):
        """Each request has the admin key, the api version, the range, its grouping, and the next page's cursor."""
        with fake_billing_api(self.billing_api()) as api:
            read_anthropic_billing(ADMIN_KEY, PLATFORM_KEY, START, END)
        costs = api.requests_to(COSTS)
        self.assertEqual(len(costs), 2)
        first = costs[0]
        self.assertEqual(first.url.host, "api.anthropic.com")
        self.assertEqual(first.headers["x-api-key"], ADMIN_KEY)
        self.assertEqual(first.headers["anthropic-version"], "2023-06-01")
        self.assertEqual(first.url.params["starting_at"], "2026-11-01T00:00:00+00:00")
        self.assertEqual(first.url.params["ending_at"], "2026-11-03T00:00:00+00:00")
        self.assertEqual(first.url.params.get_list("group_by[]"), ["description", "workspace_id"])
        self.assertEqual(costs[1].url.params["page"], "page_cost_2")
        usage = api.requests_to(USAGE)
        self.assertEqual(usage[0].url.params.get_list("group_by[]"), ["api_key_id", "workspace_id"])
        key_requests = api.requests_to(API_KEYS)
        self.assertEqual(len(key_requests), 2)
        self.assertEqual(key_requests[1].url.params["after_id"], "apikey_platform")

    def test_paginated_usage(self):
        """The usage report is read page after page."""
        first_page = get_billing_data("anthropic_billing.yaml")["usage_page_1"]
        first_page["has_more"] = True
        first_page["next_page"] = "page_usage_2"
        api = FakeBillingApi()
        api.queue(COSTS, billing_json_response(self.data["cost_page_2"]))
        api.queue(USAGE, billing_json_response(first_page), billing_json_response(self.data["usage_page_1"]))
        with fake_billing_api(api):
            billed = read_anthropic_billing(ADMIN_KEY, PLATFORM_KEY, START, END)
        usage = api.requests_to(USAGE)
        self.assertEqual(len(usage), 2)
        self.assertEqual(usage[1].url.params["page"], "page_usage_2")
        keyless = billed.api_keys[0]
        self.assertEqual(keyless.input_tokens, 100000)

    def test_unreadable_keys(self):
        """Keys that can't be read leave the usage without names."""
        api = FakeBillingApi()
        api.queue(COSTS, billing_json_response(self.data["cost_page_2"]))
        api.queue(USAGE, billing_json_response(self.data["usage_page_1"]))
        api.queue(API_KEYS, billing_json_response(self.data["error_permission"], status=403))
        with fake_billing_api(api):
            billed = read_anthropic_billing(ADMIN_KEY, PLATFORM_KEY, START, END)
        for api_key in billed.api_keys:
            self.assertEqual(api_key.name, "")
            self.assertFalse(api_key.is_platform_key)

    def test_an_endless_cursor(self):
        """A listing whose every page has more stops after MAX_PAGES pages."""
        api = FakeBillingApi()
        for _ in range(5):
            api.queue(COSTS, billing_json_response(self.data["cost_page_1"]))
        api.queue(USAGE, billing_json_response({"data": [], "has_more": False, "next_page": None}))
        api.queue(API_KEYS, billing_json_response({"data": [], "has_more": False}))
        with patch("smarter.apps.backoffice.provider.billing.anthropic_costs.MAX_PAGES", 2):
            with fake_billing_api(api):
                billed = read_anthropic_billing(ADMIN_KEY, PLATFORM_KEY, START, END)
        self.assertEqual(len(api.requests_to(COSTS)), 2)
        self.assertEqual(billed.billed_cost, Decimal("3.01"))
        self.assertEqual(billed.api_keys, [])

    def test_a_refusal(self):
        """Anthropic's error message is the error's, and never holds the key."""
        api = FakeBillingApi()
        api.queue(COSTS, billing_json_response(self.data["error_permission"], status=403))
        with fake_billing_api(api):
            with self.assertRaises(ProviderBillingError) as context:
                read_anthropic_billing(ADMIN_KEY, PLATFORM_KEY, START, END)
        message = str(context.exception)
        self.assertIn("HTTP 403: This API key does not have permission to read the cost report.", message)
        self.assertNotIn(ADMIN_KEY, message)

    def test_failures(self):
        """A failure without Anthropic's error body, an unreachable api, and answers that aren't a JSON object."""
        cases = (
            (httpx.Response(200, content=b"not json"), "something other than JSON"),
            (billing_json_response("a string"), "something other than a JSON object"),
            (httpx.Response(529, content=b"overloaded"), "answered HTTP 529"),
            (billing_json_response({"error": "overloaded"}, status=500), "answered HTTP 500"),
            (billing_json_response([], status=502), "answered HTTP 502"),
            (billing_json_response({"error": {"message": None}}, status=503), "answered HTTP 503"),
            (httpx.ReadTimeout("timed out"), "could not be reached: ReadTimeout"),
        )
        for answer, expected in cases:
            with self.subTest(expected=expected):
                api = FakeBillingApi()
                api.queue(COSTS, answer)
                with fake_billing_api(api):
                    with self.assertRaises(ProviderBillingError) as context:
                        read_anthropic_billing(ADMIN_KEY, PLATFORM_KEY, START, END)
                self.assertIn(expected, str(context.exception))
