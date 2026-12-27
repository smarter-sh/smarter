# pylint: disable=wrong-import-position
"""Test the LLMPrices model, and the price of a charge that it calculates."""

from decimal import Decimal

from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.core.account.models import ChargeTypes, LLMPrices
from smarter.apps.core.account.models.llm_prices import (
    get_cached_price,
    get_cached_split_price,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)


class TestLLMPrices(TestAccountMixin):
    """
    Test how LLMPrices prices a call's tokens, and that a saved price takes effect through the cache.

    A price is per provider, model and charge type. It may have separate input and output prices; without them, every
    token has the blended price. A dated release of a model has its base model's price until it has one of its own.
    Prices are cached, and saving or deleting one invalidates it. The class creates a Provider, and each test uses model
    names of its own.
    """

    provider: Provider

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.provider = Provider.objects.create(name="Test Provider", user_profile=cls.user_profile)
        logger.debug("Created provider: %s", cls.provider)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.provider.delete()
        # pylint: disable=broad-except
        except Exception as e:
            logger.error("Error deleting provider: %s", e)

        super().tearDownClass()
        logger.debug("Tear down complete.")

    def test_crud(self):
        """A price is created, read, changed and deleted."""
        provider_name = "test-provider" + self.hash_suffix
        model_name = "test-model" + self.hash_suffix
        price = Decimal(1.25125)
        price_precision = 6
        LLMPrices.objects.create(
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            provider=provider_name,
            model=model_name,
            price=price,
        )

        try:
            record = LLMPrices.objects.get(
                charge_type=ChargeTypes.PROMPT_COMPLETION.value, provider=provider_name, model=model_name
            )

            self.assertEqual(record.provider, provider_name)
            self.assertEqual(record.charge_type, ChargeTypes.PROMPT_COMPLETION.value)
            self.assertEqual(record.model, model_name)
            self.assertEqual(round(record.price, price_precision), round(price, price_precision))

            price = Decimal(1.75375)

            record.price = price
            record.save()

            self.assertEqual(round(record.price, price_precision), round(price, price_precision))
        # pylint: disable=broad-except
        except Exception as e:
            self.fail(f"Error during CRUD operations: {e}")
        finally:
            try:
                record.delete()
            # pylint: disable=broad-except
            except Exception as e:
                logger.error("Error deleting record: %s", e)

    def test_cost_of_is_cached_and_invalidated(self):
        """A price is cached, and saving or deleting it invalidates the cache."""
        charge_type = ChargeTypes.PROMPT_COMPLETION.value
        model_name = "test-cached-model" + self.hash_suffix
        record = LLMPrices.objects.create(
            charge_type=charge_type, provider="OpenAI", model=model_name, price=Decimal("2")
        )
        self.addCleanup(LLMPrices.objects.filter(model=model_name).delete)
        self.assertEqual(LLMPrices.cost_of(charge_type, "openai", model_name, 1000000), Decimal("2"))

        # a queryset update bypasses save(), so the cached price is still read.
        LLMPrices.objects.filter(pk=record.pk).update(price=Decimal("3"))
        self.assertEqual(get_cached_price(charge_type, "openai", model_name), Decimal("2"))

        record.price = Decimal("4")
        record.save()
        self.assertEqual(LLMPrices.cost_of(charge_type, "OPENAI", model_name, 1000000), Decimal("4"))

        record.delete()
        self.assertEqual(LLMPrices.cost_of(charge_type, "openai", model_name, 1000000), Decimal("0"))

    def test_cost_of_prices_input_and_output_tokens_apart(self):
        """With both prices and both token counts, each kind of token has its own price; otherwise, the blended one."""
        charge_type = ChargeTypes.PROMPT_COMPLETION.value
        model_name = "test-split-model" + self.hash_suffix
        LLMPrices.objects.create(
            charge_type=charge_type,
            provider="OpenAI",
            model=model_name,
            price=Decimal("2"),
            input_price=Decimal("1"),
            output_price=Decimal("4"),
        )
        self.addCleanup(LLMPrices.objects.filter(model=model_name).delete)

        split_cost = LLMPrices.cost_of(
            charge_type, "openai", model_name, 3000000, prompt_tokens=1000000, completion_tokens=2000000
        )
        self.assertEqual(split_cost, Decimal("9"))
        blended_cost = LLMPrices.cost_of(charge_type, "openai", model_name, 3000000)
        self.assertEqual(blended_cost, Decimal("6"))
        only_prompt_cost = LLMPrices.cost_of(charge_type, "openai", model_name, 3000000, prompt_tokens=1000000)
        self.assertEqual(only_prompt_cost, Decimal("6"))

    def test_cost_of_falls_back_to_the_blended_price(self):
        """A price without input and output prices, e.g. one that a person set, is the price of every token."""
        charge_type = ChargeTypes.PROMPT_COMPLETION.value
        model_name = "test-blended-model" + self.hash_suffix
        LLMPrices.objects.create(charge_type=charge_type, provider="OpenAI", model=model_name, price=Decimal("2"))
        self.addCleanup(LLMPrices.objects.filter(model=model_name).delete)

        cost = LLMPrices.cost_of(
            charge_type, "openai", model_name, 3000000, prompt_tokens=1000000, completion_tokens=2000000
        )
        self.assertEqual(cost, Decimal("6"))
        self.assertIsNone(get_cached_split_price(charge_type, "openai", model_name))

    def test_get_cached_split_price(self):
        """The input and output prices, or None without a price or when either one is missing."""
        charge_type = ChargeTypes.PROMPT_COMPLETION.value
        model_name = "test-split-price" + self.hash_suffix
        half_model_name = "test-half-split-price" + self.hash_suffix
        LLMPrices.objects.create(
            charge_type=charge_type,
            provider="OpenAI",
            model=model_name,
            price=Decimal("2"),
            input_price=Decimal("1"),
            output_price=Decimal("4"),
        )
        self.addCleanup(LLMPrices.objects.filter(model=model_name).delete)
        LLMPrices.objects.create(
            charge_type=charge_type,
            provider="OpenAI",
            model=half_model_name,
            price=Decimal("2"),
            input_price=Decimal("1"),
        )
        self.addCleanup(LLMPrices.objects.filter(model=half_model_name).delete)

        self.assertEqual(get_cached_split_price(charge_type, "openai", model_name), (Decimal("1"), Decimal("4")))
        self.assertIsNone(get_cached_split_price(charge_type, "openai", half_model_name))
        self.assertIsNone(get_cached_split_price(charge_type, "openai", "no-such-model" + self.hash_suffix))

    def test_split_price_is_cached_and_invalidated(self):
        """Saving or deleting a price invalidates its cached input and output prices too."""
        charge_type = ChargeTypes.PROMPT_COMPLETION.value
        model_name = "test-cached-split" + self.hash_suffix
        record = LLMPrices.objects.create(
            charge_type=charge_type,
            provider="OpenAI",
            model=model_name,
            price=Decimal("2"),
            input_price=Decimal("1"),
            output_price=Decimal("4"),
        )
        self.addCleanup(LLMPrices.objects.filter(model=model_name).delete)
        self.assertEqual(get_cached_split_price(charge_type, "openai", model_name), (Decimal("1"), Decimal("4")))

        # a queryset update bypasses save(), so the cached prices are still read.
        LLMPrices.objects.filter(pk=record.pk).update(input_price=Decimal("3"))
        self.assertEqual(get_cached_split_price(charge_type, "openai", model_name), (Decimal("1"), Decimal("4")))

        record.input_price = Decimal("5")
        record.save()
        self.assertEqual(get_cached_split_price(charge_type, "openai", model_name), (Decimal("5"), Decimal("4")))
        cost = LLMPrices.cost_of(
            charge_type, "OPENAI", model_name, 2000000, prompt_tokens=1000000, completion_tokens=1000000
        )
        self.assertEqual(cost, Decimal("9"))

        record.delete()
        self.assertIsNone(get_cached_split_price(charge_type, "openai", model_name))

    def test_is_priced(self):
        """A charge type, provider and model are priced only when a price exists for them."""
        charge_type = ChargeTypes.PROMPT_COMPLETION.value
        model_name = "test-is-priced" + self.hash_suffix
        LLMPrices.objects.create(charge_type=charge_type, provider="OpenAI", model=model_name, price=Decimal("2"))
        self.addCleanup(LLMPrices.objects.filter(model=model_name).delete)

        self.assertTrue(LLMPrices.is_priced(charge_type, "OPENAI", model_name))
        self.assertFalse(LLMPrices.is_priced(charge_type, "openai", "no-such-model" + self.hash_suffix))
        self.assertFalse(LLMPrices.is_priced(charge_type, None, model_name))

    def test_a_dated_release_has_its_base_models_price(self):
        """A dated release without a price has its base model's, until it gets its own."""
        provider = "test-provider" + self.hash_suffix
        base = "test-model" + self.hash_suffix
        dated = f"{base}-2024-07-18"
        charge_type = ChargeTypes.PROMPT_COMPLETION.value
        self.addCleanup(LLMPrices.objects.filter(provider=provider).delete)
        self.assertFalse(LLMPrices.is_priced(charge_type, provider, dated))
        self.assertEqual(LLMPrices.cost_of(charge_type, provider, dated, 1_000_000), 0)

        LLMPrices.objects.create(
            charge_type=charge_type,
            provider=provider,
            model=base,
            price=Decimal("2"),
            input_price=Decimal("1"),
            output_price=Decimal("5"),
        )
        for name in (dated, f"{base}-20240718", f"{base}@20240718"):
            self.assertTrue(LLMPrices.is_priced(charge_type, provider.upper(), name))
            self.assertEqual(LLMPrices.cost_of(charge_type, provider, name, 1_000_000), Decimal("2"))
            split = LLMPrices.cost_of(charge_type, provider, name, 2_000_000, 1_000_000, 1_000_000)
            self.assertEqual(split, Decimal("6"))
        # another model, whose name only starts as the base's does, isn't a release of it.
        for name in (f"{base}-mini", f"{base}-mini-2024-07-18", f"{base}-0718", "2024-07-18"):
            self.assertFalse(LLMPrices.is_priced(charge_type, provider, name))

        LLMPrices.objects.create(charge_type=charge_type, provider=provider, model=dated, price=Decimal("3"))
        self.assertEqual(LLMPrices.cost_of(charge_type, provider, dated, 1_000_000), Decimal("3"))
