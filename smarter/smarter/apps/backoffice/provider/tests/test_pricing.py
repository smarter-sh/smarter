"""Test smarter.apps.backoffice.provider.pricing: which prices price a Provider's tokens."""

from decimal import Decimal

from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.pricing import (
    api_host,
    priced_provider_name,
    priced_provider_name_by_id,
)
from smarter.apps.core.account.models import ChargeTypes, LLMPrices
from smarter.apps.core.account.tests.mixins import TestAccountMixin

from .base_classes import TestProviderQueuedTasksMixin

VENDOR_URL = "https://api.pricing-vendor.example/v1/"
"""The API host of the test's priced vendor: a made-up one, so that no other Provider of the database shares it."""


class TestPricedProviderName(TestAccountMixin, TestProviderQueuedTasksMixin):
    """A Provider is priced with its own prices, else with those of the priced Provider whose API host it calls."""

    vendor: Provider
    same_host: Provider
    own_prices: Provider
    other_host: Provider
    no_url: Provider

    @classmethod
    def create_provider(cls, role: str, base_url: str) -> Provider:
        """Create a Provider of the test's account."""
        provider = Provider.objects.create(
            name=f"test_pricing_{role}_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            description="A Provider for unit testing its prices.",
            base_url=base_url,
        )
        return provider

    @classmethod
    def create_price(cls, provider: Provider) -> None:
        """Give a Provider a price of its own."""
        LLMPrices.objects.create(
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            provider=provider.name,
            model="test-model",
            price=Decimal("1.00"),
        )

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.vendor = cls.create_provider("vendor", VENDOR_URL)
        cls.same_host = cls.create_provider("same_host", "https://API.Pricing-Vendor.example/v2/")
        cls.own_prices = cls.create_provider("own_prices", VENDOR_URL)
        cls.other_host = cls.create_provider("other_host", "https://api.unpriced-vendor.example/v1/")
        cls.no_url = cls.create_provider("no_url", "")
        cls.create_price(cls.vendor)
        cls.create_price(cls.own_prices)

    @classmethod
    def tearDownClass(cls):
        providers = [cls.vendor, cls.same_host, cls.own_prices, cls.other_host, cls.no_url]
        names = [provider.name for provider in providers]
        LLMPrices.objects.filter(provider__in=names).delete()
        Provider.objects.filter(name__in=names).delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        for provider in (self.vendor, self.same_host, self.own_prices, self.other_host, self.no_url):
            priced_provider_name_by_id.invalidate(provider.pk)  # type: ignore[attr-defined]

    def test_api_host(self):
        """The host of a base URL, in lower case."""
        self.assertEqual(api_host("https://API.Anthropic.com/v1/"), "api.anthropic.com")
        self.assertEqual(api_host(""), "")
        self.assertEqual(api_host(None), "")

    def test_a_provider_with_prices_keeps_its_own(self):
        """A Provider whose name has prices is priced with them, even when it shares a priced Provider's host."""
        self.assertEqual(priced_provider_name(self.vendor), self.vendor.name)
        self.assertEqual(priced_provider_name(self.own_prices), self.own_prices.name)

    def test_a_provider_without_prices_is_priced_as_its_api_host(self):
        """A Provider without prices that calls a priced Provider's API host, in any case, is priced as that Provider."""
        self.assertEqual(priced_provider_name(self.same_host), self.vendor.name)

    def test_any_other_provider_keeps_its_own_name(self):
        """A Provider without prices, whose host no priced Provider calls, or without a base URL, keeps its name."""
        self.assertEqual(priced_provider_name(self.other_host), self.other_host.name)
        self.assertEqual(priced_provider_name(self.no_url), self.no_url.name)

    def test_no_provider(self):
        """Without a Provider, or for one that no longer exists, there is no name."""
        self.assertIsNone(priced_provider_name(None))
        self.assertIsNone(priced_provider_name_by_id(0))

    def test_the_fallback_prices_the_tokens(self):
        """A charge priced as the vendor costs the vendor's price, where the Provider's own name costs nothing."""
        priced_as = priced_provider_name(self.same_host)
        charge_type = ChargeTypes.PROMPT_COMPLETION.value
        own_cost = LLMPrices.cost_of(charge_type, self.same_host.name, "test-model", 1000000)
        vendor_cost = LLMPrices.cost_of(charge_type, priced_as, "test-model", 1000000)
        self.assertEqual(own_cost, Decimal("0"))
        self.assertEqual(vendor_cost, Decimal("1.00000000"))
