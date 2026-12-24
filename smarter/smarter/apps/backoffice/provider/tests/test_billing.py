"""
Test :mod:`smarter.apps.backoffice.provider.billing`: which vendor's billing a Provider has, its admin key, and read_billing.

No test sends a request to a provider: OpenAI's billing api is a :class:`FakeBillingApi`, and Anthropic's reader is
a stand-in.
"""

import os
from datetime import date
from decimal import Decimal
from typing import Optional
from unittest.mock import MagicMock, patch

from smarter.apps.backoffice.provider.billing import (
    READERS,
    admin_api_key,
    admin_api_key_secret_name,
    billing_vendor,
    cached_billed_usage,
    read_billing,
)
from smarter.apps.backoffice.provider.billing.base import (
    BilledUsage,
    ProviderBillingError,
)
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.signals import (
    provider_billing_failed,
    provider_billing_read,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.secret.models import Secret
from smarter.lib.typing import SmarterDictType

from .base_classes import (
    FakeBillingApi,
    TestProviderQueuedTasksMixin,
    billing_json_response,
    fake_billing_api,
    get_billing_data,
)

COSTS = "/v1/organization/costs"
USAGE = "/v1/organization/usage/completions"
SMARTER_KEYS = "/v1/organization/projects/proj_smarter/api_keys"
DEVELOPER_KEYS = "/v1/organization/projects/proj_developers/api_keys"
ADMIN_KEY = "sk-admin-test-not-a-real-key"
PLATFORM_KEY = "sk-proj-abc-platform-wxyz"
START = date(2026, 11, 1)
END = date(2026, 11, 2)
RECORDED = Decimal("0.40")


class TestProviderBilling(TestAccountMixin, TestProviderQueuedTasksMixin):
    """A Provider's billing, as a superuser's usage report reads it."""

    openai_provider: Provider
    anthropic_provider: Provider
    other_provider: Provider
    data: SmarterDictType

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.data = get_billing_data("openai_billing.yaml")
        cls.openai_provider = Provider.objects.create(
            name=f"test_billing_openai_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            description="A Provider whose billing is OpenAI's, for unit testing.",
            base_url="https://api.openai.com/v1/",
        )
        cls.anthropic_provider = Provider.objects.create(
            name=f"test_billing_anthropic_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            description="A Provider whose billing is Anthropic's, for unit testing.",
            base_url="https://API.Anthropic.com/v1/",
        )
        cls.other_provider = Provider.objects.create(
            name=f"test_billing_other_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            description="A Provider without a billing api, for unit testing.",
            base_url="https://api.example-llm.com/v1/",
        )

    @classmethod
    def tearDownClass(cls):
        providers = [cls.openai_provider, cls.anthropic_provider, cls.other_provider]
        provider_ids = [provider.pk for provider in providers]
        Secret.objects.filter(user_profile__account=cls.account).delete()
        Provider.objects.filter(pk__in=provider_ids).delete()
        super().tearDownClass()

    def tearDown(self):
        """Forget the billing that a test cached."""
        for provider in (self.openai_provider, self.anthropic_provider, self.other_provider):
            cached_billed_usage.invalidate(provider.pk, START, END)  # type: ignore[attr-defined]
        super().tearDown()

    def admin_secret(self, provider: Provider, user_profile: Optional[UserProfile] = None) -> Secret:
        """
        Create a Provider's admin API key Secret for one test.

        :param provider: The Provider.
        :param user_profile: The Secret's owner, by default the Provider's.
        :returns: The Secret.
        """
        owner = user_profile or self.user_profile
        secret = Secret.objects.create(
            user_profile=owner,
            name=admin_api_key_secret_name(provider),
            description="A provider's admin API key, for unit testing.",
            encrypted_value=Secret.encrypt(ADMIN_KEY),
        )
        self.addCleanup(Secret.objects.filter(pk=secret.pk).delete)
        return secret

    def provider_api_key(self, provider: Provider, value: str) -> Secret:
        """
        Give a Provider an api_key Secret, the platform's key when the environment has none, for one test.

        :param provider: The Provider.
        :param value: The key.
        :returns: The Secret.
        """
        secret = Secret.objects.create(
            user_profile=self.user_profile,
            name=f"{provider.name}_platform_key",
            description="A provider's API key, for unit testing.",
            encrypted_value=Secret.encrypt(value),
        )
        Provider.objects.filter(pk=provider.pk).update(api_key=secret)
        self.addCleanup(Secret.objects.filter(pk=secret.pk).delete)
        self.addCleanup(Provider.objects.filter(pk=provider.pk).update, api_key=None)
        return secret

    def platform_key(self, provider: Provider, key: Optional[str]):
        """
        The environment of a test, with the key that the platform sends to a Provider, or without one.

        :param provider: The Provider.
        :param key: The key, or None for none.
        :returns: A patch of the environment.
        """
        name = f"{provider.name.upper()}_API_KEY"
        environment = dict(os.environ)
        environment.pop(name, None)
        if key is not None:
            environment[name] = key
        retval = patch.dict(os.environ, environment, clear=True)
        return retval

    def openai_api(self) -> FakeBillingApi:
        """A fake OpenAI billing api, with one read's answers."""
        api = FakeBillingApi()
        api.queue(COSTS, billing_json_response(self.data["costs_page_1"]))
        api.queue(COSTS, billing_json_response(self.data["costs_page_2"]))
        api.queue(USAGE, billing_json_response(self.data["usage_page_1"]))
        api.queue(USAGE, billing_json_response(self.data["usage_page_2"]))
        api.queue(SMARTER_KEYS, billing_json_response(self.data["project_keys_proj_smarter"]))
        api.queue(DEVELOPER_KEYS, billing_json_response({"object": "list", "data": [], "has_more": False}))
        return api

    def test_billing_vendor(self):
        """The vendor is the API host's, case aside, or the name's when there is no base url."""
        self.assertEqual(billing_vendor(self.openai_provider), "openai")
        self.assertEqual(billing_vendor(self.anthropic_provider), "anthropic")
        self.assertIsNone(billing_vendor(self.other_provider))
        self.assertEqual(billing_vendor(Provider(name="OpenAI", base_url=None)), "openai")
        self.assertEqual(billing_vendor(Provider(name="anthropic", base_url="")), "anthropic")
        self.assertIsNone(billing_vendor(Provider(name="mistral", base_url=None)))

    def test_admin_api_key_secret_name(self):
        self.assertEqual(admin_api_key_secret_name(Provider(name="OpenAI")), "openai_admin_api_key")

    def test_admin_api_key(self):
        """The key is the value of the Provider owner's Secret, and no one else's."""
        self.assertIsNone(admin_api_key(self.openai_provider))
        self.admin_secret(self.openai_provider, user_profile=self.non_admin_user_profile)
        self.assertIsNone(admin_api_key(self.openai_provider))
        self.admin_secret(self.openai_provider)
        self.assertEqual(admin_api_key(self.openai_provider), ADMIN_KEY)

    def test_unsupported(self):
        """A provider without a billing api that Smarter can read."""
        billing = read_billing(self.other_provider, START, END, RECORDED)
        self.assertEqual(billing.status, "unsupported")
        self.assertEqual(billing.vendor, "")
        self.assertTrue(billing.message)
        self.assertIsNone(billing.fetched_at)
        self.assertAlmostEqual(billing.recorded_cost, 0.40)
        self.assertEqual(billing.billed_cost, 0.0)

    def test_not_configured(self):
        """A Provider without its admin API key Secret says which Secret to create."""
        billing = read_billing(self.openai_provider, START, END, RECORDED)
        self.assertEqual(billing.status, "not_configured")
        self.assertEqual(billing.vendor, "openai")
        self.assertIn(admin_api_key_secret_name(self.openai_provider), billing.message)
        self.assertAlmostEqual(billing.recorded_cost, 0.40)

    def test_ok(self):
        """The vendor's billing, beside what Smarter recorded, and the platform's own key among the org's keys."""
        self.admin_secret(self.openai_provider)
        with self.platform_key(self.openai_provider, PLATFORM_KEY):
            with fake_billing_api(self.openai_api()) as api, patch.object(provider_billing_read, "send") as read:
                billing = read_billing(self.openai_provider, START, END, RECORDED)
        self.assertEqual(billing.status, "ok", billing.message)
        read.assert_called_once_with(
            sender=cached_billed_usage,
            provider=self.openai_provider,
            vendor="openai",
            start=START,
            end=END,
        )
        self.assertEqual(billing.message, "")
        self.assertEqual(billing.vendor, "openai")
        self.assertIsNotNone(billing.fetched_at)
        self.assertAlmostEqual(billing.billed_cost, 1.00)
        self.assertAlmostEqual(billing.recorded_cost, 0.40)
        self.assertAlmostEqual(billing.unrecorded_cost, 0.60)
        self.assertEqual(len(billing.days), 2)
        self.assertEqual(billing.line_items[0].name, "gpt-6-luna, input")
        self.assertEqual(billing.projects[0].project_id, "proj_developers")
        platform_keys = [api_key.key_id for api_key in billing.api_keys if api_key.is_platform_key]
        self.assertEqual(platform_keys, ["key_platform"])
        self.assertEqual(api.requests[0].headers["authorization"], f"Bearer {ADMIN_KEY}")
        # the report's JSON has the billing in camelCase.
        self.assertIn("unrecordedCost", billing.to_json())

    def test_without_the_platform_key(self):
        """Without the platform's own key, the billing is read, and no key is the platform's."""
        self.admin_secret(self.openai_provider)
        with self.platform_key(self.openai_provider, None):
            with fake_billing_api(self.openai_api()):
                billing = read_billing(self.openai_provider, START, END, RECORDED)
        self.assertEqual(billing.status, "ok", billing.message)
        for api_key in billing.api_keys:
            self.assertFalse(api_key.is_platform_key)

    def test_the_platform_key_from_the_providers_secret(self):
        """Without the environment's key, the platform's key is the Provider's api_key Secret, as it sends it."""
        self.admin_secret(self.openai_provider)
        self.provider_api_key(self.openai_provider, PLATFORM_KEY)
        with self.platform_key(self.openai_provider, None):
            with fake_billing_api(self.openai_api()):
                billing = read_billing(self.openai_provider, START, END, RECORDED)
        self.assertEqual(billing.status, "ok", billing.message)
        platform_keys = [api_key.key_id for api_key in billing.api_keys if api_key.is_platform_key]
        self.assertEqual(platform_keys, ["key_platform"])

    def test_the_readers_platform_key(self):
        """The reader gets the environment's key first, else the Provider's api_key Secret, else None."""
        self.admin_secret(self.anthropic_provider)
        reader = MagicMock(return_value=BilledUsage())
        with patch.dict(READERS, {"anthropic": reader}):
            with self.platform_key(self.anthropic_provider, None):
                cached_billed_usage(self.anthropic_provider.pk, START, END)
            reader.assert_called_once_with(ADMIN_KEY, None, START, END)
            cached_billed_usage.invalidate(self.anthropic_provider.pk, START, END)  # type: ignore[attr-defined]
            reader.reset_mock()
            self.provider_api_key(self.anthropic_provider, "sk-ant-api03-from-the-secret")
            with self.platform_key(self.anthropic_provider, None):
                cached_billed_usage(self.anthropic_provider.pk, START, END)
            reader.assert_called_once_with(ADMIN_KEY, "sk-ant-api03-from-the-secret", START, END)
            cached_billed_usage.invalidate(self.anthropic_provider.pk, START, END)  # type: ignore[attr-defined]
            reader.reset_mock()
            with self.platform_key(self.anthropic_provider, "sk-ant-api03-from-the-environment"):
                cached_billed_usage(self.anthropic_provider.pk, START, END)
            reader.assert_called_once_with(ADMIN_KEY, "sk-ant-api03-from-the-environment", START, END)

    def test_billing_is_cached(self):
        """A second read is the cache's, until it is invalidated."""
        self.admin_secret(self.openai_provider)
        with self.platform_key(self.openai_provider, PLATFORM_KEY):
            with fake_billing_api(self.openai_api()) as first:
                read_billing(self.openai_provider, START, END, RECORDED)
            with fake_billing_api() as second:
                billing = read_billing(self.openai_provider, START, END, Decimal("0.10"))
            self.assertEqual(second.requests, [])
            self.assertEqual(billing.status, "ok")
            # the recorded cost is the caller's, not the cache's.
            self.assertAlmostEqual(billing.unrecorded_cost, 0.90)
            cached_billed_usage.invalidate(self.openai_provider.pk, START, END)  # type: ignore[attr-defined]
            with fake_billing_api(self.openai_api()) as third:
                read_billing(self.openai_provider, START, END, RECORDED)
        self.assertTrue(first.requests)
        self.assertTrue(third.requests)

    def test_an_error_is_not_cached(self):
        """The vendor's refusal is an error, with its message; the next read asks the vendor again."""
        self.admin_secret(self.openai_provider)
        refusal = FakeBillingApi()
        refusal.queue(COSTS, billing_json_response(self.data["error_invalid_key"], status=401))
        with self.platform_key(self.openai_provider, PLATFORM_KEY):
            with fake_billing_api(refusal), patch.object(provider_billing_failed, "send") as failed:
                billing = read_billing(self.openai_provider, START, END, RECORDED)
            self.assertEqual(billing.status, "error")
            failed.assert_called_once()
            self.assertEqual(failed.call_args.kwargs["provider"], self.openai_provider)
            self.assertEqual(failed.call_args.kwargs["vendor"], "openai")
            self.assertIn("Incorrect API key provided.", failed.call_args.kwargs["error"])
            self.assertEqual(billing.vendor, "openai")
            self.assertIn("Incorrect API key provided.", billing.message)
            self.assertNotIn(ADMIN_KEY, billing.message)
            self.assertAlmostEqual(billing.recorded_cost, 0.40)
            with fake_billing_api(self.openai_api()):
                billing = read_billing(self.openai_provider, START, END, RECORDED)
        self.assertEqual(billing.status, "ok")

    def test_each_vendor_has_its_reader(self):
        """An Anthropic Provider's billing is read by Anthropic's reader, with the admin and platform keys."""
        self.admin_secret(self.anthropic_provider)
        billed = BilledUsage(billed_cost=Decimal("2.00"))
        reader = MagicMock(return_value=billed)
        with self.platform_key(self.anthropic_provider, "sk-ant-api03-platform"):
            with patch.dict(READERS, {"anthropic": reader}):
                billing = read_billing(self.anthropic_provider, START, END, RECORDED)
        reader.assert_called_once_with(ADMIN_KEY, "sk-ant-api03-platform", START, END)
        self.assertEqual(billing.status, "ok")
        self.assertEqual(billing.vendor, "anthropic")
        self.assertAlmostEqual(billing.unrecorded_cost, 1.60)

    def test_cached_billed_usage_refuses(self):
        """Without a vendor, or without an admin key, there is nothing to read."""
        with self.assertRaises(ProviderBillingError):
            cached_billed_usage(self.other_provider.pk, START, END)
        with self.assertRaises(ProviderBillingError):
            cached_billed_usage(self.openai_provider.pk, START, END)
