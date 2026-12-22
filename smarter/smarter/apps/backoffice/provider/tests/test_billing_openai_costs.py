"""Test :mod:`smarter.apps.backoffice.provider.billing.openai_costs`: reading OpenAI's Costs and Usage apis, with a fake api."""

from datetime import date
from decimal import Decimal
from unittest.mock import patch

import httpx

from smarter.apps.backoffice.provider.billing.base import ProviderBillingError
from smarter.apps.backoffice.provider.billing.openai_costs import read_openai_billing
from smarter.apps.backoffice.provider.tests.base_classes import (
    FakeBillingApi,
    billing_json_response,
    fake_billing_api,
    get_billing_data,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

COSTS = "/v1/organization/costs"
USAGE = "/v1/organization/usage/completions"
SMARTER_KEYS = "/v1/organization/projects/proj_smarter/api_keys"
DEVELOPER_KEYS = "/v1/organization/projects/proj_developers/api_keys"
ADMIN_KEY = "sk-admin-test-not-a-real-key"
PLATFORM_KEY = "sk-proj-abc-platform-wxyz"
START = date(2026, 11, 1)
END = date(2026, 11, 2)


class TestReadOpenAIBilling(SmarterTestBase):
    """What OpenAI billed: costs by day, line item and project, and each key's usage, over paginated responses."""

    data: dict

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.data = get_billing_data("openai_billing.yaml")

    def billing_api(self) -> FakeBillingApi:
        """A fake OpenAI with two pages of costs and usage, the platform's project's keys, and no others."""
        api = FakeBillingApi()
        api.queue(COSTS, billing_json_response(self.data["costs_page_1"]))
        api.queue(COSTS, billing_json_response(self.data["costs_page_2"]))
        api.queue(USAGE, billing_json_response(self.data["usage_page_1"]))
        api.queue(USAGE, billing_json_response(self.data["usage_page_2"]))
        api.queue(SMARTER_KEYS, billing_json_response(self.data["project_keys_proj_smarter"]))
        forbidden = billing_json_response(self.data["error_invalid_key"], status=403)
        api.queue(DEVELOPER_KEYS, forbidden)
        return api

    def test_billed_usage(self):
        """The costs of both pages, by day, line item and project, the costliest first."""
        with fake_billing_api(self.billing_api()):
            billed = read_openai_billing(ADMIN_KEY, PLATFORM_KEY, START, END)
        self.assertEqual(billed.billed_cost, Decimal("1.00"))
        days = [(day.day, day.cost) for day in billed.days]
        self.assertEqual(days, [(date(2026, 11, 1), 0.30), (date(2026, 11, 2), 0.70)])
        line_items = [(item.name, item.cost) for item in billed.line_items]
        self.assertEqual(line_items, [("gpt-6-luna, input", 0.95), ("gpt-6-luna, output", 0.05)])
        projects = [(project.project_id, project.cost) for project in billed.projects]
        self.assertEqual(projects, [("proj_developers", 0.70), ("proj_smarter", 0.30)])

    def test_api_keys(self):
        """Each key's usage, summed over both pages, the most tokens first; the platform's key is recognized."""
        with fake_billing_api(self.billing_api()):
            billed = read_openai_billing(ADMIN_KEY, PLATFORM_KEY, START, END)
        self.assertEqual([api_key.key_id for api_key in billed.api_keys], ["key_developer", "key_platform"])
        developer = billed.api_keys[0]
        # its project's keys could not be read, so it has no name.
        self.assertEqual((developer.name, developer.hint), ("", ""))
        self.assertEqual(developer.project_id, "proj_developers")
        self.assertFalse(developer.is_platform_key)
        platform = billed.api_keys[1]
        self.assertEqual(platform.name, "Smarter platform")
        self.assertEqual(platform.hint, "sk-proj-abc...wxyz")
        self.assertEqual(platform.requests, 6)
        self.assertEqual(platform.input_tokens, 1500)
        self.assertEqual(platform.output_tokens, 300)
        self.assertTrue(platform.is_platform_key)

    def test_without_the_platform_key(self):
        """Without the platform's key, no key is the platform's."""
        with fake_billing_api(self.billing_api()):
            billed = read_openai_billing(ADMIN_KEY, None, START, END)
        for api_key in billed.api_keys:
            self.assertFalse(api_key.is_platform_key)

    def test_requests(self):
        """Each request has the admin key, the range, and the next page's cursor."""
        with fake_billing_api(self.billing_api()) as api:
            read_openai_billing(ADMIN_KEY, PLATFORM_KEY, START, END)
        costs = api.requests_to(COSTS)
        self.assertEqual(len(costs), 2)
        first = costs[0]
        self.assertEqual(first.url.host, "api.openai.com")
        self.assertEqual(first.headers["authorization"], f"Bearer {ADMIN_KEY}")
        self.assertEqual(first.url.params["start_time"], "1793491200")
        self.assertEqual(first.url.params["end_time"], "1793664000")
        self.assertEqual(first.url.params["bucket_width"], "1d")
        self.assertEqual(first.url.params.get_list("group_by"), ["line_item", "project_id"])
        self.assertNotIn("page", first.url.params)
        self.assertEqual(costs[1].url.params["page"], "page_costs_2")
        usage = api.requests_to(USAGE)
        self.assertEqual(usage[1].url.params["page"], "page_usage_2")
        self.assertEqual(usage[0].url.params.get_list("group_by"), ["api_key_id", "project_id"])

    def test_an_endless_cursor(self):
        """A listing whose every page has more stops after MAX_PAGES pages."""
        endless = self.data["costs_page_1"]
        api = FakeBillingApi()
        for _ in range(5):
            api.queue(COSTS, billing_json_response(endless))
        api.queue(USAGE, billing_json_response(self.data["usage_page_2"]))
        api.queue(DEVELOPER_KEYS, billing_json_response({"object": "list", "data": [], "has_more": False}))
        api.queue(SMARTER_KEYS, billing_json_response(self.data["project_keys_proj_smarter"]))
        with patch("smarter.apps.backoffice.provider.billing.openai_costs.MAX_PAGES", 3):
            with fake_billing_api(api):
                billed = read_openai_billing(ADMIN_KEY, PLATFORM_KEY, START, END)
        self.assertEqual(len(api.requests_to(COSTS)), 3)
        self.assertEqual(billed.billed_cost, Decimal("0.90"))

    def test_paginated_project_keys(self):
        """A project's keys are read page after page, from the last id."""
        first_page = get_billing_data("openai_billing.yaml")["project_keys_proj_smarter"]
        first_page["has_more"] = True
        second_page = {"object": "list", "data": [], "has_more": False, "last_id": None}
        api = FakeBillingApi()
        api.queue(COSTS, billing_json_response(self.data["costs_page_2"]))
        api.queue(
            USAGE, billing_json_response(self.data["usage_page_1"]), billing_json_response(self.data["usage_page_2"])
        )
        api.queue(SMARTER_KEYS, billing_json_response(first_page), billing_json_response(second_page))
        api.queue(DEVELOPER_KEYS, billing_json_response(self.data["error_invalid_key"], status=403))
        with fake_billing_api(api):
            billed = read_openai_billing(ADMIN_KEY, PLATFORM_KEY, START, END)
        key_requests = api.requests_to(SMARTER_KEYS)
        self.assertEqual(len(key_requests), 2)
        self.assertEqual(key_requests[1].url.params["after"], "key_platform")
        names = [key.name for key in billed.api_keys]
        self.assertIn("Smarter platform", names)

    def test_a_refusal(self):
        """OpenAI's error message is the error's."""
        api = FakeBillingApi()
        api.queue(COSTS, billing_json_response(self.data["error_invalid_key"], status=401))
        with fake_billing_api(api):
            with self.assertRaises(ProviderBillingError) as context:
                read_openai_billing(ADMIN_KEY, PLATFORM_KEY, START, END)
        message = str(context.exception)
        self.assertIn("HTTP 401: Incorrect API key provided.", message)
        self.assertNotIn(ADMIN_KEY, message)

    def test_failures(self):
        """A failure without OpenAI's error body, an unreachable api, and answers that aren't a JSON object."""
        not_json = httpx.Response(200, content=b"<html>maintenance</html>")
        a_list = billing_json_response([1, 2, 3])
        server_error = httpx.Response(500, content=b"oops")
        error_without_message = billing_json_response({"error": "no"}, status=502)
        error_list = billing_json_response(["no"], status=503)
        error_blank = billing_json_response({"error": {"message": ""}}, status=504)
        unreachable = httpx.ConnectError("connection refused")
        cases = (
            (not_json, "something other than JSON"),
            (a_list, "something other than a JSON object"),
            (server_error, "answered HTTP 500"),
            (error_without_message, "answered HTTP 502"),
            (error_list, "answered HTTP 503"),
            (error_blank, "answered HTTP 504"),
            (unreachable, "could not be reached: ConnectError"),
        )
        for answer, expected in cases:
            with self.subTest(expected=expected):
                api = FakeBillingApi()
                api.queue(COSTS, answer)
                with fake_billing_api(api):
                    with self.assertRaises(ProviderBillingError) as context:
                        read_openai_billing(ADMIN_KEY, PLATFORM_KEY, START, END)
                self.assertIn(expected, str(context.exception))
