"""Test the initialize_llm_prices management command, and the price catalog that it reads."""

import os
import tempfile
from decimal import Decimal

import yaml

from smarter.apps.core.account.billing.prices import (
    SEEDED_CHARGE_TYPES,
    LLMPriceCatalogEntry,
    blended_price,
    load_llm_price_catalog,
)
from smarter.apps.core.account.models import ChargeTypes, LLMPrices, LLMPriceSource

from .base import CommandTestBase


class TestInitializeLLMPrices(CommandTestBase):
    """Test that the catalog's missing prices are created, for each charge type, and existing ones kept."""

    def setUp(self):
        super().setUp()
        # a provider of its own, so that the test creates no price that another test could see.
        self.provider = self.unique("test_provider")
        self.addCleanup(LLMPrices.objects.filter(provider=self.provider).delete)
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def catalog_file(self, prices: list[dict]) -> str:
        """Write a catalog to a temporary file, and return its path."""
        path = os.path.join(self.folder.name, "llm_prices.yaml")
        with open(path, "w", encoding="utf-8") as catalog_file:
            yaml.safe_dump({"prices": prices}, catalog_file)
        return path

    def entry(self, model: str = "test-model", input_price: str = "0.10", output_price: str = "0.50") -> dict:
        """A catalog entry of the test's provider."""
        return {
            "provider": self.provider,
            "model": model,
            "input": input_price,
            "output": output_price,
            "source": "https://example.com/pricing",
            "checked": "2026-11-23",
        }

    def test_blended_price(self):
        """Three input tokens to one output token: $0.10 in and $0.50 out is $0.20 per million tokens."""
        entry = LLMPriceCatalogEntry.model_validate(self.entry())
        self.assertEqual(blended_price(entry), Decimal("0.20"))

    def test_creates_each_charge_type(self):
        """Each model is priced for completion, plugin and tool charges, at its blended price."""
        output = self.run_command("initialize_llm_prices", file=self.catalog_file([self.entry()]))
        self.assertIn("Created 3 LLM prices, and kept 0", output)
        prices = LLMPrices.objects.filter(provider=self.provider, model="test-model")
        self.assertEqual(set(prices.values_list("charge_type", flat=True)), set(SEEDED_CHARGE_TYPES))
        for price in prices:
            self.assertEqual(price.price, Decimal("0.20"))
        cost = LLMPrices.cost_of(ChargeTypes.PROMPT_COMPLETION.value, self.provider.upper(), "test-model", 1_000_000)
        self.assertEqual(cost, Decimal("0.20"))

    def test_keeps_existing_prices(self):
        """Running it again creates nothing, and an operator's price is never changed."""
        path = self.catalog_file([self.entry()])
        self.run_command("initialize_llm_prices", file=path)
        LLMPrices.objects.filter(provider=self.provider, charge_type=ChargeTypes.PROMPT_COMPLETION.value).update(
            price=Decimal("9.99")
        )
        output = self.run_command("initialize_llm_prices", file=path)
        self.assertIn("Created 0 LLM prices, and kept 3", output)
        completion = LLMPrices.objects.get(provider=self.provider, charge_type=ChargeTypes.PROMPT_COMPLETION.value)
        self.assertEqual(completion.price, Decimal("9.99"))

    def test_records_the_source(self):
        """A created price is the catalog's, with its page and its input and output prices."""
        self.run_command("initialize_llm_prices", file=self.catalog_file([self.entry()]))
        for price in LLMPrices.objects.filter(provider=self.provider):
            self.assertEqual(price.source, LLMPriceSource.CATALOG)
            self.assertEqual(price.source_url, "https://example.com/pricing")
            self.assertEqual(price.input_price, Decimal("0.10"))
            self.assertEqual(price.output_price, Decimal("0.50"))
            checked_at = price.checked_at
            assert checked_at is not None
            self.assertEqual(checked_at.date().isoformat(), "2026-11-23")

    def test_adopts_an_unchanged_price(self):
        """A price from before prices had a source is the catalog's again, when it is still the catalog's price."""
        path = self.catalog_file([self.entry()])
        self.run_command("initialize_llm_prices", file=path)
        prices = LLMPrices.objects.filter(provider=self.provider)
        prices.update(source=LLMPriceSource.HUMAN, source_url="", input_price=None, output_price=None, checked_at=None)
        changed = prices.filter(charge_type=ChargeTypes.PROMPT_COMPLETION.value)
        changed.update(price=Decimal("9.99"))
        self.run_command("initialize_llm_prices", file=path)
        for price in LLMPrices.objects.filter(provider=self.provider):
            with self.subTest(charge_type=price.charge_type):
                if price.charge_type == ChargeTypes.PROMPT_COMPLETION.value:
                    self.assertEqual(price.source, LLMPriceSource.HUMAN)
                    self.assertEqual(price.source_url, "")
                    self.assertEqual(price.price, Decimal("9.99"))
                else:
                    self.assertEqual(price.source, LLMPriceSource.CATALOG)
                    self.assertEqual(price.source_url, "https://example.com/pricing")
                    self.assertEqual(price.input_price, Decimal("0.10"))

    def test_never_adopts_a_persons_price_with_a_page(self):
        """A person's price that has a page of its own stays the person's, even at the catalog's price."""
        path = self.catalog_file([self.entry()])
        self.run_command("initialize_llm_prices", file=path)
        prices = LLMPrices.objects.filter(provider=self.provider)
        prices.update(source=LLMPriceSource.HUMAN, source_url="https://example.com/my-prices")
        self.run_command("initialize_llm_prices", file=path)
        sources = set(prices.values_list("source", flat=True))
        self.assertEqual(sources, {LLMPriceSource.HUMAN})

    def test_an_invalid_catalog_fails(self):
        """A catalog with a negative price, or an unknown field, fails, and creates nothing."""
        bad_prices = [self.entry(input_price="-1")]
        with self.assertRaises(SystemExit):
            self.run_command("initialize_llm_prices", file=self.catalog_file(bad_prices))
        unknown_field = [{**self.entry(), "currency": "EUR"}]
        with self.assertRaises(SystemExit):
            self.run_command("initialize_llm_prices", file=self.catalog_file(unknown_field))
        self.assertFalse(LLMPrices.objects.filter(provider=self.provider).exists())

    def test_the_platforms_catalog_is_valid(self):
        """The catalog that platforms start with is valid, and each of its entries has a source."""
        catalog = load_llm_price_catalog()
        self.assertTrue(catalog.prices)
        for entry in catalog.prices:
            with self.subTest(model=entry.model):
                self.assertTrue(entry.source.startswith("https://"))
                self.assertGreater(blended_price(entry), 0)

    def test_the_platforms_catalog_lists_each_model_once(self):
        """Each provider's model has one entry, so the catalog never holds two prices for it."""
        catalog = load_llm_price_catalog()
        keys = [(entry.provider, entry.model) for entry in catalog.prices]
        self.assertEqual(len(keys), len(set(keys)))
