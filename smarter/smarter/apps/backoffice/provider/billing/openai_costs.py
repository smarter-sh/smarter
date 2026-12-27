"""
Read what OpenAI billed, from its organization Costs and Usage apis, with an OpenAI Admin key.

- ``GET /v1/organization/costs``: the cost of each day, grouped by line item and project.
- ``GET /v1/organization/usage/completions``: the requests and tokens of each API key and project.
- ``GET /v1/organization/projects/<project id>/api_keys``: the names and redacted values of the keys that were used.

An Admin key is not an API key: it is created in the organization's settings, and it can read these apis but can't
call a model. The responses are modeled with the fields that the reader uses; OpenAI adds others, so every model
allows extra fields.
"""

from datetime import date, datetime
from datetime import timezone as dt_timezone
from decimal import Decimal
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

VENDOR = "openai"
"""The name of the vendor whose billing this module reads."""

BASE_URL = "https://api.openai.com/v1/organization"
"""The base url of OpenAI's organization api, which has its Costs and Usage apis."""

PAGE_LIMIT = 31
"""Daily buckets per page: the most that the usage api allows, and no more than the costs api's."""


class OpenAIModel(BaseModel):
    """The base of OpenAI's response models: extra fields are allowed, since OpenAI adds its own."""

    model_config = ConfigDict(extra="allow")


class OpenAICostAmount(OpenAIModel):
    """A cost: ``value`` in dollars, in ``currency``."""

    value: float = 0.0
    currency: str = "usd"


class OpenAICostResult(OpenAIModel):
    """
    One cost of one day, for one line item and project.

    ``line_item`` is what was billed, e.g. a model's input tokens, and ``project_id`` is the project that was billed.
    """

    amount: OpenAICostAmount = Field(default_factory=OpenAICostAmount)
    line_item: Optional[str] = None
    project_id: Optional[str] = None


class OpenAICostBucket(OpenAIModel):
    """One day of costs."""

    start_time: int
    results: list[OpenAICostResult] = Field(default_factory=list)


class OpenAICostPage(OpenAIModel):
    """
    One page of the costs, with one bucket per day.

    ``has_more`` says whether there is another page, which is requested with ``next_page``.
    """

    data: list[OpenAICostBucket] = Field(default_factory=list)
    has_more: bool = False
    next_page: Optional[str] = None


class OpenAIUsageResult(OpenAIModel):
    """
    The tokens and requests of one API key in one day, in one project.

    It covers completions only, not e.g. embeddings or images.
    """

    input_tokens: int = 0
    output_tokens: int = 0
    num_model_requests: int = 0
    api_key_id: Optional[str] = None
    project_id: Optional[str] = None


class OpenAIUsageBucket(OpenAIModel):
    """One day of completions usage."""

    start_time: int
    results: list[OpenAIUsageResult] = Field(default_factory=list)


class OpenAIUsagePage(OpenAIModel):
    """
    One page of the completions usage, with one bucket per day.

    ``has_more`` says whether there is another page, which is requested with ``next_page``.
    """

    data: list[OpenAIUsageBucket] = Field(default_factory=list)
    has_more: bool = False
    next_page: Optional[str] = None


class OpenAIProjectApiKey(OpenAIModel):
    """
    One of a project's API keys, without the key itself.

    ``redacted_value`` shows only the key's start and end, by which :func:`~.base.key_matches_hint` recognizes the
    Provider's own key.
    """

    id: str
    name: Optional[str] = None
    redacted_value: Optional[str] = None


class OpenAIProjectApiKeyList(OpenAIModel):
    """
    One page of the list of a project's API keys.

    ``has_more`` says whether there is another page, which starts after ``last_id``.
    """

    data: list[OpenAIProjectApiKey] = Field(default_factory=list)
    has_more: bool = False
    last_id: Optional[str] = None


def error_text(response: httpx.Response) -> str:
    """
    The message of an OpenAI error response, e.g. ``{"error": {"message": "..."}}``, or its HTTP status.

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
    GET a path of OpenAI's organization api.

    :param client: The client, with the Admin key.
    :param path: The path, relative to :data:`BASE_URL`.
    :param params: The query string.
    :returns: The JSON body.
    :raises ProviderBillingError: if OpenAI refused, failed, or answered with something other than a JSON object.
    """
    try:
        response = client.get(path, params=params)
    except httpx.HTTPError as e:
        raise ProviderBillingError(f"OpenAI {path} could not be reached: {type(e).__name__}") from e
    if response.status_code >= 400:
        logger.warning("OpenAI %s answered %s", path, response.status_code)
        raise ProviderBillingError(f"OpenAI {path} answered {error_text(response)}")
    try:
        body = response.json()
    except ValueError as e:
        raise ProviderBillingError(f"OpenAI {path} answered with something other than JSON.") from e
    if not isinstance(body, dict):
        raise ProviderBillingError(f"OpenAI {path} answered with something other than a JSON object.")
    return body


def bucket_day(start_time: int) -> date:
    """
    Return the day of a daily bucket, in UTC.

    :param start_time: When the bucket starts, as a Unix time.
    :returns: The day.
    """
    moment = datetime.fromtimestamp(start_time, tz=dt_timezone.utc)
    retval = moment.date()
    return retval


def read_costs(client: httpx.Client, start: date, end: date) -> CostTally:
    """
    The costs of each day of a range, by line item and project.

    :param client: The client.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The tally.
    """
    tally = CostTally()
    params: SmarterDictType = {
        "start_time": int(range_start(start).timestamp()),
        "end_time": int(range_end(end).timestamp()),
        "bucket_width": "1d",
        "group_by": ["line_item", "project_id"],
        "limit": PAGE_LIMIT,
    }
    for _ in range(MAX_PAGES):
        body = get_json(client, "/costs", params)
        page = OpenAICostPage.model_validate(body)
        for bucket in page.data:
            day = bucket_day(bucket.start_time)
            for result in bucket.results:
                amount = Decimal(str(result.amount.value))
                line_item = result.line_item or ""
                project_id = result.project_id or ""
                tally.add(day, amount, line_item, project_id)
        if not page.has_more or not page.next_page:
            break
        params["page"] = page.next_page
    return tally


def read_key_usage(client: httpx.Client, start: date, end: date) -> dict[tuple[str, str], OpenAIUsageResult]:
    """
    The completions requests and tokens of each API key and project over a range.

    :param client: The client.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The usage, by key id and project id; either may be empty.
    """
    totals: dict[tuple[str, str], OpenAIUsageResult] = {}
    params: SmarterDictType = {
        "start_time": int(range_start(start).timestamp()),
        "end_time": int(range_end(end).timestamp()),
        "bucket_width": "1d",
        "group_by": ["api_key_id", "project_id"],
        "limit": PAGE_LIMIT,
    }
    for _ in range(MAX_PAGES):
        body = get_json(client, "/usage/completions", params)
        page = OpenAIUsagePage.model_validate(body)
        for bucket in page.data:
            for result in bucket.results:
                key = (result.api_key_id or "", result.project_id or "")
                total = totals.get(key)
                if total is None:
                    total = OpenAIUsageResult(api_key_id=key[0], project_id=key[1])
                    totals[key] = total
                total.input_tokens += result.input_tokens
                total.output_tokens += result.output_tokens
                total.num_model_requests += result.num_model_requests
        if not page.has_more or not page.next_page:
            break
        params["page"] = page.next_page
    return totals


def read_project_keys(client: httpx.Client, project_id: str) -> dict[str, OpenAIProjectApiKey]:
    """
    A project's API keys, by id.

    A project whose keys can't be read has none: the report then shows key ids only.

    :param client: The client.
    :param project_id: The project's id.
    :returns: Its keys.
    """
    retval: dict[str, OpenAIProjectApiKey] = {}
    params: SmarterDictType = {"limit": 100}
    path = f"/projects/{project_id}/api_keys"
    for _ in range(MAX_PAGES):
        try:
            body = get_json(client, path, params)
        except ProviderBillingError:
            return retval
        page = OpenAIProjectApiKeyList.model_validate(body)
        for api_key in page.data:
            retval[api_key.id] = api_key
        if not page.has_more or not page.last_id:
            break
        params["after"] = page.last_id
    return retval


def billed_api_keys(
    client: httpx.Client, usage: dict[tuple[str, str], OpenAIUsageResult], platform_key: Optional[str]
) -> list[ProviderBilledApiKey]:
    """
    Each API key's usage, named from its project's keys, the most tokens first.

    :param client: The client.
    :param usage: The usage by key id and project id.
    :param platform_key: The key that the platform calls OpenAI with, to recognize it, or None.
    :returns: The keys.
    """
    project_keys: dict[str, dict[str, OpenAIProjectApiKey]] = {}
    retval: list[ProviderBilledApiKey] = []
    for (key_id, project_id), total in usage.items():
        if project_id and project_id not in project_keys:
            project_keys[project_id] = read_project_keys(client, project_id)
        known_keys = project_keys.get(project_id, {})
        known_key = known_keys.get(key_id)
        name = ""
        hint = ""
        if known_key is not None:
            name = known_key.name or ""
            hint = known_key.redacted_value or ""
        api_key = ProviderBilledApiKey(
            key_id=key_id,
            name=name,
            hint=hint,
            project_id=project_id,
            requests=total.num_model_requests,
            input_tokens=total.input_tokens,
            output_tokens=total.output_tokens,
            is_platform_key=key_matches_hint(platform_key, hint),
        )
        retval.append(api_key)
    retval = sorted_by_tokens(retval)
    return retval


def read_openai_billing(admin_key: str, platform_key: Optional[str], start: date, end: date) -> BilledUsage:
    """
    What OpenAI billed the organization of an Admin key over a range of days.

    :param admin_key: The OpenAI Admin key. Never log it.
    :param platform_key: The key that the platform calls OpenAI with, to recognize it among the keys, or None.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The usage.
    :raises ProviderBillingError: if OpenAI refused or failed.
    """
    headers = {"Authorization": f"Bearer {admin_key}", "Content-Type": "application/json"}
    with httpx.Client(base_url=BASE_URL, headers=headers, timeout=TIMEOUT) as client:
        tally = read_costs(client, start, end)
        usage = read_key_usage(client, start, end)
        api_keys = billed_api_keys(client, usage, platform_key)
    retval = BilledUsage(
        billed_cost=tally.total,
        days=tally.days(),
        line_items=tally.line_items(),
        projects=tally.projects(),
        api_keys=api_keys,
    )
    return retval


__all__ = ["VENDOR", "read_openai_billing"]
