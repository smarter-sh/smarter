"""
The prices with which Smarter turns the tokens of an LLM call into a cost in USD.

Every charge records its cost when it is created, and budgets, usage reports and dashboards add up those costs. An
operator enters each model's price in the Django admin. A model without a price costs nothing, so a budget in USD never
stops its use.

**What it provides**

- :class:`LLMPrices`: the price of a charge type, a provider and a model, in USD per million tokens.
  :meth:`LLMPrices.cost_of` returns the cost of a call, and :meth:`LLMPrices.is_priced` tells whether a price exists.
- :func:`get_cached_price` and :func:`get_cached_split_price`: the cached lookups that ``cost_of()`` uses.
- :func:`priced_model`: the name of the model whose price applies to a dated release.
- :class:`LLMPriceSource`: who set a price.

**How it works**

Suppose that ``gpt-4o-mini`` costs $0.15 per million input tokens and $0.60 per million output tokens. A Proxy call uses
1,000 prompt tokens and 500 completion tokens, and the provider answers with the name ``gpt-4o-mini-2024-07-18``::

    LLMPrices.cost_of("completion", "OpenAI", "gpt-4o-mini-2024-07-18", 1500, 1000, 500)  # Decimal("0.00045000")

The dated release has no price of its own, so :func:`priced_model` returns ``gpt-4o-mini``. That price has both an input
and an output price, so each kind of token is charged at its own rate.

A new price affects only later charges. Charges that already exist keep the cost that they were created with.
"""

import re
from decimal import Decimal
from typing import Optional

from cache_results import cache_results

# django stuff
from django.db import models

# our stuff
from smarter.lib import logging
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


@cache_results()
def get_cached_price(charge_type: str, provider: str, model: str) -> Optional[Decimal]:
    """
    Return the blended price, in USD per million tokens, of a charge type, provider and model.

    Every charge needs a price, so the lookup is cached. Saving or deleting an :class:`LLMPrices` row invalidates it.

    :param charge_type: The charge type, e.g. ``completion``.
    :param provider: The provider's name in lower case, which is matched ignoring case.
    :param model: The model's name, which must match exactly.
    :returns: The price, or None if there is none.
    """
    return (
        LLMPrices.objects.filter(charge_type=charge_type, provider__iexact=provider, model=model)
        .values_list("price", flat=True)
        .first()
    )


@cache_results()
def get_cached_split_price(charge_type: str, provider: str, model: str) -> Optional[tuple[Decimal, Decimal]]:
    """
    Return the separate input and output prices, in USD per million tokens, of a charge type, provider and model.

    An operator may enter a price without them. Its tokens are then all priced at the blended price of
    :func:`get_cached_price`. This lookup is cached and invalidated in the same way as that one.

    :param charge_type: The charge type, e.g. ``completion``.
    :param provider: The provider's name in lower case, which is matched ignoring case.
    :param model: The model's name, which must match exactly.
    :returns: The input and output prices, or None if there is no price, or it lacks either one.
    """
    row = (
        LLMPrices.objects.filter(charge_type=charge_type, provider__iexact=provider, model=model)
        .values_list("input_price", "output_price")
        .first()
    )
    if row is None:
        return None
    input_price, output_price = row
    if input_price is None or output_price is None:
        return None
    retval = (input_price, output_price)
    return retval


DATED_MODEL = re.compile(r"^(?P<base>.+)[-@](?:\d{4}-\d{2}-\d{2}|\d{8})$")
"""
Matches the name of a model's dated release, and captures the model's base name.

Examples are ``gpt-4o-mini-2024-07-18`` and ``claude-sonnet-4-6-20260217``. A provider that is asked for ``gpt-4o-mini``
answers with the name of the release that it used, and a Proxy's calls are charged under the name in the answer.
"""


def priced_model(charge_type: str, provider: str, model: str) -> str:
    """
    Return the name of the model whose price applies to a call.

    :param charge_type: The charge type, e.g. ``completion``.
    :param provider: The provider's name in lower case.
    :param model: The model's name, as the call is charged.
    :returns: The same model if it has its own price, or isn't a dated release (:data:`DATED_MODEL`). Otherwise its base
        name, whether or not that has a price.
    """
    if get_cached_price(charge_type, provider, model) is not None:
        return model
    dated = DATED_MODEL.match(model)
    if dated is None:
        return model
    retval = dated.group("base")
    return retval


class LLMPriceSource(models.TextChoices):
    """
    Who set a price, stored in ``LLMPrices.source``.

    Every price in use has the source ``HUMAN``, because only an operator sets prices. The other two sources are
    retired: ``CATALOG`` is the price catalog and ``LLM`` the Smarter LLM Price Checker, which set prices automatically
    until they were removed. Migration ``0026_delete_catalog_and_checker_prices`` deleted the rows that they had set.
    """

    CATALOG = "catalog", "Price catalog"
    """The retired price catalog set the price. No row has this source."""

    LLM = "llm", "Smarter LLM Price Checker"
    """The retired Smarter LLM Price Checker set the price. No row has this source."""

    HUMAN = "human", "A person"
    """A person set the price, e.g. in the Django admin.

    Smarter never changes it automatically.
    """


class LLMPrices(TimestampedModel):
    """
    One entry of the platform's price list: what a provider's model costs, in US dollars per million tokens.

    LLM providers publish their prices on a web page, e.g. $0.15 per million input tokens and $0.60 per million output
    tokens for ``gpt-4o-mini``, and don't include the cost in the answer to a prompt. Smarter therefore keeps a price
    list of its own, and uses it to convert the tokens of every call into money. Budgets, usage reports and charts are
    only as accurate as this list.

    A person maintains the list, because providers change their prices without notice. An operator adds an entry in
    the Django admin for each model that the platform offers, and compares it with the provider's page from time to
    time. The price may include a markup, for an organization that bills its departments or clients for more than the
    provider's price. **A model without an entry is free as far as Smarter knows:** its charges have a cost of 0, and
    never use up a budget that is measured in dollars.

    :meth:`cost_of` reads the price when a charge is created, and the result becomes the charge's ``total_cost``. A
    new price therefore applies to later charges only. The combination of charge type, provider and model is unique.

    **Fields**

    - ``charge_type``: a value of :class:`~smarter.apps.core.account.models.ChargeTypes`, e.g. ``completion``.
    - ``provider`` and ``model``: the names under which calls are charged. The provider's name is matched ignoring case,
      and the model's exactly.
    - ``price``: one blended price for every token, in USD per million, including any markup.
    - ``input_price`` and ``output_price``: the provider's own prices for input and output tokens. When both are set,
      and a call's prompt and completion tokens are known, they are used instead of ``price``.
    - ``source``: an :class:`LLMPriceSource`, which is always a person.
    - ``source_url`` and ``checked_at``: the provider's page that publishes the price, and when a person last compared
      them.

    **Example**::

        LLMPrices.objects.create(
            charge_type="completion",
            provider="openai",
            model="gpt-4o-mini",
            price=Decimal("0.30"),
            input_price=Decimal("0.15"),
            output_price=Decimal("0.60"),
        )

    Save and delete rows one at a time, because a queryset's ``update()`` doesn't invalidate the cached prices.

    :TODO: create a Choice or FK to charge_type field.
    :TODO: create some form of referential integrity for model and provider fields.
    :TODO: establish reasonable boundaries on price field.
    """

    charge_type = models.CharField(max_length=20)
    provider = models.CharField(max_length=255)
    model = models.CharField(max_length=255)
    price = models.DecimalField(max_digits=10, decimal_places=6)
    source = models.CharField(
        max_length=20,
        choices=LLMPriceSource.choices,
        default=LLMPriceSource.HUMAN,
        help_text="Who set the price.",
    )
    source_url = models.URLField(
        max_length=2048,
        blank=True,
        default="",
        help_text="The provider's page that publishes the model's price.",
    )
    input_price = models.DecimalField(
        max_digits=10,
        decimal_places=6,
        null=True,
        blank=True,
        help_text="The provider's price, in USD per million input tokens, that the price was blended from.",
    )
    output_price = models.DecimalField(
        max_digits=10,
        decimal_places=6,
        null=True,
        blank=True,
        help_text="The provider's price, in USD per million output tokens, that the price was blended from.",
    )
    checked_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the price was last checked against its source.",
    )

    # pylint: disable=C0115
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["charge_type", "provider", "model"], name="account_llmprices_unique"),
        ]

    def __str__(self) -> str:
        """
        Return the type of charge, the provider, the model and the price.

        :returns: The four values, separated by hyphens.
        """
        return f"{self.charge_type} - {self.provider} - {self.model} - {self.price}"

    def save(self, *args, **kwargs):
        """
        Save the price, and invalidate its cached values.

        :param args: Passed to Django's ``save()``.
        :param kwargs: Passed to Django's ``save()``.
        """
        super().save(*args, **kwargs)
        self.invalidate_cached_prices()

    def delete(self, *args, **kwargs):
        """
        Delete the price, and invalidate its cached values.

        :param args: Passed to Django's ``delete()``.
        :param kwargs: Passed to Django's ``delete()``.
        :returns: Django's ``(count, counts by model)``.
        """
        retval = super().delete(*args, **kwargs)
        self.invalidate_cached_prices()
        return retval

    def invalidate_cached_prices(self) -> None:
        """Invalidate the cached prices of the row's charge type, provider and model."""
        provider = self.provider.lower()
        get_cached_price.invalidate(self.charge_type, provider, self.model)  # type: ignore[attr-defined]
        get_cached_split_price.invalidate(self.charge_type, provider, self.model)  # type: ignore[attr-defined]

    @classmethod
    def cost_of(
        cls,
        charge_type: Optional[str],
        provider: Optional[str],
        model: Optional[str],
        total_tokens: int,
        prompt_tokens: Optional[int] = None,
        completion_tokens: Optional[int] = None,
    ) -> Decimal:
        """
        Return the cost in USD of a call's tokens.

        The first of these prices that exists is used:

        1. The separate input and output prices, if the price has both, and the prompt and completion tokens are both
           given.
        2. The blended ``price``, for every token.

        A dated release without its own price, e.g. ``gpt-4o-mini-2024-07-18``, is priced as its base model
        (:func:`priced_model`). A call that has no price costs 0.

        :param charge_type: The charge type, e.g. ``completion``.
        :param provider: The provider's name, matched ignoring case.
        :param model: The model's name.
        :param total_tokens: All of the call's tokens. When it is 0, the cost is 0.
        :param prompt_tokens: The call's prompt (input) tokens, if known.
        :param completion_tokens: The call's completion (output) tokens, if known.
        :returns: The cost, to eight decimal places.
        """
        if not (charge_type and provider and model and total_tokens):
            return Decimal("0")
        provider_key = provider.lower()
        model = priced_model(charge_type, provider_key, model)
        million = Decimal(1000000)
        has_split_tokens = prompt_tokens is not None and completion_tokens is not None
        if has_split_tokens:
            split_price = get_cached_split_price(charge_type, provider_key, model)
            if split_price is not None:
                input_price, output_price = split_price
                input_cost = Decimal(prompt_tokens) * input_price  # type: ignore[arg-type]
                output_cost = Decimal(completion_tokens) * output_price  # type: ignore[arg-type]
                split_cost = (input_cost + output_cost) / million
                return split_cost.quantize(Decimal("0.00000001"))
        price = get_cached_price(charge_type, provider_key, model)
        if price is None:
            return Decimal("0")
        blended_cost = Decimal(total_tokens) * price / million
        return blended_cost.quantize(Decimal("0.00000001"))

    @classmethod
    def is_priced(cls, charge_type: Optional[str], provider: Optional[str], model: Optional[str]) -> bool:
        """
        Return whether a charge type, provider and model have a price.

        It distinguishes a call that has no price from one that is free, since :meth:`cost_of` returns 0 for both.

        :param charge_type: The charge type.
        :param provider: The provider's name, matched ignoring case.
        :param model: The model's name.
        :returns: True if there is a price.
        """
        if not (charge_type and provider and model):
            return False
        provider_key = provider.lower()
        model = priced_model(charge_type, provider_key, model)
        price = get_cached_price(charge_type, provider_key, model)
        retval = price is not None
        return retval


__all__ = ["LLMPriceSource", "LLMPrices", "get_cached_price", "get_cached_split_price", "priced_model"]
