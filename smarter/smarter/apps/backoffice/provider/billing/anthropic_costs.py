"""
Read what Anthropic billed, from its Admin api's cost and usage reports, with an Anthropic Admin key.

- ``GET /v1/organizations/cost_report``: the cost of each day, grouped by description and workspace.
- ``GET /v1/organizations/usage_report/messages``: the tokens of each API key and workspace.
- ``GET /v1/organizations/api_keys``: the names and hints of the organization's keys.

An Admin key (``sk-ant-admin...``) is not an API key: it is created in the organization's settings, and it can read
these reports but can't call a model. The cost report's amounts are decimal strings in cents. The responses are
modeled with the fields that the reader uses; Anthropic adds others, so every model allows extra fields.
"""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Optional

import httpx
from pydantic import BaseModel, ConfigDict, Field

from smarter.apps.backoffice.provider.api.web.reports.usage_contract import (
    ProviderBilledApiKey,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .base import (
    MAX_PAGES,
    TIMEOUT,
    BilledUsage,
    CostTally,
    ProviderBillingError,
    key_matches_hint,
    range_end,
    range_start,
    sorted_by_tokens,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROVIDER_LOGGING])

VENDOR = "anthropic"
"""The name of the vendor whose billing this module reads."""

BASE_URL = "https://api.anthropic.com/v1/organizations"
"""The base url of Anthropic's Admin api."""

ANTHROPIC_VERSION = "2023-06-01"
"""The version of Anthropic's api, which every request must send in its ``anthropic-version`` header."""

PAGE_LIMIT = 31
"""Daily buckets per page: the most that the reports allow."""
CENTS_PER_DOLLAR = Decimal(100)
"""Converts the cost report's amounts, which are in cents, to dollars."""


class AnthropicModel(BaseModel):
    """The base of Anthropic's response models: extra fields are allowed, since Anthropic adds its own."""

    model_config = ConfigDict(extra="allow")


class AnthropicCostResult(AnthropicModel):
    """
    One cost of one day, for one description and workspace.

    ``amount`` is in cents, as a decimal string, e.g. ``"123.45"``. ``description`` says what was billed, and
    ``workspace_id`` is None for the organization's default workspace.
    """

    amount: str = "0"
    description: Optional[str] = None
    workspace_id: Optional[str] = None


class AnthropicCostBucket(AnthropicModel):
    """One day of costs."""

    starting_at: datetime
    results: list[AnthropicCostResult] = Field(default_factory=list)


class AnthropicCostPage(AnthropicModel):
    """
    One page of the cost report, with one bucket per day.

    ``has_more`` says whether there is another page, which is requested with ``next_page``.
    """

    data: list[AnthropicCostBucket] = Field(default_factory=list)
    has_more: bool = False
    next_page: Optional[str] = None


class AnthropicCacheCreation(AnthropicModel):
    """The tokens written to the prompt cache."""

    ephemeral_1h_input_tokens: int = 0
    ephemeral_5m_input_tokens: int = 0


class AnthropicUsageResult(AnthropicModel):
    """
    The tokens that one API key used in one day, in one workspace.

    Input tokens are reported in three parts, which :attr:`input_tokens` adds up.
    """

    uncached_input_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation: AnthropicCacheCreation = Field(default_factory=AnthropicCacheCreation)
    output_tokens: int = 0
    api_key_id: Optional[str] = None
    workspace_id: Optional[str] = None

    @property
    def input_tokens(self) -> int:
        """Every input token: uncached, read from the cache, and written to it."""
        cache_written = self.cache_creation.ephemeral_1h_input_tokens + self.cache_creation.ephemeral_5m_input_tokens
        retval = self.uncached_input_tokens + self.cache_read_input_tokens + cache_written
        return retval


class AnthropicUsageBucket(AnthropicModel):
    """One day of messages usage."""

    results: list[AnthropicUsageResult] = Field(default_factory=list)


class AnthropicUsagePage(AnthropicModel):
    """
    One page of the messages usage report, with one bucket per day.

    ``has_more`` says whether there is another page, which is requested with ``next_page``.
    """

    data: list[AnthropicUsageBucket] = Field(default_factory=list)
    has_more: bool = False
    next_page: Optional[str] = None


class AnthropicApiKey(AnthropicModel):
    """
    One of the organization's API keys, without the key itself.

    ``partial_key_hint`` shows only the key's start and end, by which :func:`~.base.key_matches_hint` recognizes the
    Provider's own key.
    """

    id: str
    name: Optional[str] = None
    partial_key_hint: Optional[str] = None


class AnthropicApiKeyList(AnthropicModel):
    """
    One page of the list of the organization's API keys.

    ``has_more`` says whether there is another page, which starts after ``last_id``.
    """

    data: list[AnthropicApiKey] = Field(default_factory=list)
    has_more: bool = False
    last_id: Optional[str] = None


def error_text(response: httpx.Response) -> str:
    """
    The message of an Anthropic error response, e.g. ``{"error": {"message": "..."}}``, or its HTTP status.

    :param response: The response.
    :returns: The message.
    """
    retval = f"HTTP {response.status_code}"
    try:
        body = response.json()
    except ValueError:
        return retval
    if not isinstance(body, dict):
        return retval
    error = body.get("error")
    if not isinstance(error, dict):
        return retval
    message = error.get("message")
    if isinstance(message, str) and message:
        retval = f"{retval}: {message}"
    return retval


def get_json(client: httpx.Client, path: str, params: SmarterDictType) -> SmarterDictType:
    """
    GET a path of Anthropic's organization api.

    :param client: The client, with the Admin key.
    :param path: The path, relative to :data:`BASE_URL`.
    :param params: The query string.
    :returns: The JSON body.
    :raises ProviderBillingError: if Anthropic refused, failed, or answered with something other than a JSON object.
    """
    try:
        response = client.get(path, params=params)
    except httpx.HTTPError as e:
        raise ProviderBillingError(f"Anthropic {path} could not be reached: {type(e).__name__}") from e
    if response.status_code >= 400:
        logger.warning("Anthropic %s answered %s", path, response.status_code)
        raise ProviderBillingError(f"Anthropic {path} answered {error_text(response)}")
    try:
        body = response.json()
    except ValueError as e:
        raise ProviderBillingError(f"Anthropic {path} answered with something other than JSON.") from e
    if not isinstance(body, dict):
        raise ProviderBillingError(f"Anthropic {path} answered with something other than a JSON object.")
    return body


def dollars(amount: str) -> Decimal:
    """
    A cost report's amount, a decimal string in cents, in dollars.

    :param amount: The amount, e.g. ``"123.45"`` for $1.2345.
    :returns: The amount in dollars, or 0 if it is not a number.
    """
    try:
        cents = Decimal(amount)
    except InvalidOperation:
        return Decimal("0")
    retval = cents / CENTS_PER_DOLLAR
    return retval


def report_range_params(start: date, end: date) -> SmarterDictType:
    """
    Return the query string of a report over a range of days, in daily buckets.

    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The query parameters, whose times are in UTC.
    """
    retval: SmarterDictType = {
        "starting_at": range_start(start).isoformat(),
        "ending_at": range_end(end).isoformat(),
        "bucket_width": "1d",
        "limit": PAGE_LIMIT,
    }
    return retval


def read_costs(client: httpx.Client, start: date, end: date) -> CostTally:
    """
    The costs of each day of a range, by description and workspace.

    :param client: The client.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The tally.
    """
    tally = CostTally()
    params = report_range_params(start, end)
    params["group_by[]"] = ["description", "workspace_id"]
    for _ in range(MAX_PAGES):
        body = get_json(client, "/cost_report", params)
        page = AnthropicCostPage.model_validate(body)
        for bucket in page.data:
            day = bucket.starting_at.date()
            for result in bucket.results:
                amount = dollars(result.amount)
                description = result.description or ""
                workspace_id = result.workspace_id or ""
                tally.add(day, amount, description, workspace_id)
        if not page.has_more or not page.next_page:
            break
        params["page"] = page.next_page
    return tally


def read_key_usage(client: httpx.Client, start: date, end: date) -> dict[tuple[str, str], AnthropicUsageResult]:
    """
    The tokens of each API key and workspace over a range.

    :param client: The client.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The usage, by key id and workspace id; either may be empty.
    """
    totals: dict[tuple[str, str], AnthropicUsageResult] = {}
    params = report_range_params(start, end)
    params["group_by[]"] = ["api_key_id", "workspace_id"]
    for _ in range(MAX_PAGES):
        body = get_json(client, "/usage_report/messages", params)
        page = AnthropicUsagePage.model_validate(body)
        for bucket in page.data:
            for result in bucket.results:
                key = (result.api_key_id or "", result.workspace_id or "")
                total = totals.get(key)
                if total is None:
                    total = AnthropicUsageResult(api_key_id=key[0], workspace_id=key[1])
                    totals[key] = total
                total.uncached_input_tokens += result.input_tokens
                total.output_tokens += result.output_tokens
        if not page.has_more or not page.next_page:
            break
        params["page"] = page.next_page
    return totals


def read_api_keys(client: httpx.Client) -> dict[str, AnthropicApiKey]:
    """
    The organization's API keys, by id.

    Keys that can't be read are left out: the report then shows key ids only.

    :param client: The client.
    :returns: The keys.
    """
    retval: dict[str, AnthropicApiKey] = {}
    params: SmarterDictType = {"limit": 1000}
    for _ in range(MAX_PAGES):
        try:
            body = get_json(client, "/api_keys", params)
        except ProviderBillingError:
            return retval
        page = AnthropicApiKeyList.model_validate(body)
        for api_key in page.data:
            retval[api_key.id] = api_key
        if not page.has_more or not page.last_id:
            break
        params["after_id"] = page.last_id
    return retval


def billed_api_keys(
    usage: dict[tuple[str, str], AnthropicUsageResult],
    known_keys: dict[str, AnthropicApiKey],
    platform_key: Optional[str],
) -> list[ProviderBilledApiKey]:
    """
    Each API key's usage, named from the organization's keys, the most tokens first.

    The messages usage report counts no requests, so each key's ``requests`` is 0.

    :param usage: The usage by key id and workspace id, whose ``uncached_input_tokens`` hold every input token.
    :param known_keys: The organization's keys, by id.
    :param platform_key: The key that the platform calls Anthropic with, to recognize it, or None.
    :returns: The keys.
    """
    retval: list[ProviderBilledApiKey] = []
    for (key_id, workspace_id), total in usage.items():
        known_key = known_keys.get(key_id)
        name = ""
        hint = ""
        if known_key is not None:
            name = known_key.name or ""
            hint = known_key.partial_key_hint or ""
        api_key = ProviderBilledApiKey(
            key_id=key_id,
            name=name,
            hint=hint,
            project_id=workspace_id,
            requests=0,
            input_tokens=total.uncached_input_tokens,
            output_tokens=total.output_tokens,
            is_platform_key=key_matches_hint(platform_key, hint),
        )
        retval.append(api_key)
    retval = sorted_by_tokens(retval)
    return retval


def read_anthropic_billing(admin_key: str, platform_key: Optional[str], start: date, end: date) -> BilledUsage:
    """
    What Anthropic billed the organization of an Admin key over a range of days.

    :param admin_key: The Anthropic Admin key. Never log it.
    :param platform_key: The key that the platform calls Anthropic with, to recognize it among the keys, or None.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The usage.
    :raises ProviderBillingError: if Anthropic refused or failed.
    """
    headers = {"x-api-key": admin_key, "anthropic-version": ANTHROPIC_VERSION}
    with httpx.Client(base_url=BASE_URL, headers=headers, timeout=TIMEOUT) as client:
        tally = read_costs(client, start, end)
        usage = read_key_usage(client, start, end)
        known_keys = read_api_keys(client)
    retval = BilledUsage(
        billed_cost=tally.total,
        days=tally.days(),
        line_items=tally.line_items(),
        projects=tally.projects(),
        api_keys=billed_api_keys(usage, known_keys, platform_key),
    )
    return retval


__all__ = ["VENDOR", "read_anthropic_billing"]
