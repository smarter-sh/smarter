"""
ONE-OFF DATA MIGRATION: backfill the charges of journaled prompts, run by ``manage.py migrations_backfill_journal_charges``.

Tentatively deprecated in January 2028, and then removed with its command, tests and docs page: by then the journal
entries it reads are past their retention.

Not part of the platform's normal operation: nothing else imports it. It repairs the charges of the prompts that the
journal recorded, but whose charges can't be linked to their journal entries, from before December 10, 2026.

The usage reports of Providers say who made each call by joining a call's charges on the key of its journal entry
(:mod:`smarter.apps.core.account.reports.charges`). Two kinds of prompt left charges that can't be joined:

- An LLMClient's prompt, before its charges carried the key of its journal entry (``journal_key``). Its charges
  were aggregated, which keeps their totals, and then deleted, which loses who made the call.
- A prompt sent through the retired prompt passthrough, ``/api/v1/prompts/passthrough/<provider>/``, which checked
  budgets but charged nothing at all.

Each of those journal entries still holds the provider's response, with its token usage and model. This module
plans one charge per resource that the prompt is charged to, as the code that serves it charges today, and creates
them with the entry's key and time:

- An LLMClient's prompt is charged to its Provider, the LLMClient, the user who pays for it (the person prompting in
  the web console's workbench, otherwise the LLMClient's owner), that user's account, and the Smarter API key that
  sent it, if any. Its tokens are already in :class:`~smarter.apps.core.account.models.AggregatedCharges`, so its charges
  are created already aggregated (``aggregated_at``): they name who made the call, and are never counted twice.
- A passthrough prompt is charged to the Provider, the user, the user's account and the API key. Its tokens were
  never counted, so its charges are aggregated by the next hourly run, like any new charge, unless
  ``count_in_totals`` is False.

A prompt whose entry already has a charge is left alone, so the backfill can run any number of times. An LLMClient's
journal entry records the usage of its last completion, so the tokens of a prompt's earlier tool-call iterations are
not attributed: the Provider's report shows them in its unattributed row.
"""

import json as std_json
import re
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Optional

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from smarter.apps.core.account.models import Charge, ChargeTypes, LLMPrices, UserProfile
from smarter.apps.core.account.reports.charges import locator_id
from smarter.apps.core.journal.models import SAMJournal
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__)

LLMCLIENT_THING = "LLMClient"
"""The thing of an LLMClient's prompt entries."""
PROMPT_THING = "Prompt"
"""The thing of the retired passthrough's entries, and of the cli's prompt entries, which are skipped."""
PROMPT_COMMAND = "prompt"
"""The command of every prompt entry."""
SUCCESS_STATUS = 200
"""Only a prompt that succeeded used tokens that the response reports."""

PASSTHROUGH_PATH = re.compile(r"^/api/v1/prompts/passthrough/(?P<provider>[^/]+)/?$")
"""The path of the retired prompt passthrough, whose last segment is the Provider's name."""

MAX_SEARCH_DEPTH = 8
"""How deep :func:`usage_of` looks for a completion in a response."""


@dataclass
class JournalUsage:
    """The token usage that a provider's response reports, and the model that answered."""

    model: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


@dataclass
class PlannedCharges:
    """The charges of one journal entry: one per resource, with the same usage."""

    journal_key: str
    created_at: datetime
    provider_name: str
    usage: JournalUsage
    resource_locators: list[str]
    already_aggregated: bool
    priced_as: str = ""
    """The provider name whose prices price the usage, if not ``provider_name``'s."""


@dataclass
class BackfillResult:
    """What a backfill found and did."""

    entries: int = 0
    planned: list[PlannedCharges] = field(default_factory=list)
    skipped: Counter = field(default_factory=Counter)
    charges_created: int = 0

    def planned_of_kind(self, already_aggregated: bool) -> list[PlannedCharges]:
        """
        The planned entries of one kind.

        :param already_aggregated: True for LLMClient prompts, False for passthrough prompts.
        :returns: The planned entries.
        """
        retval = [plan for plan in self.planned if plan.already_aggregated == already_aggregated]
        return retval


def usage_from_dict(document: SmarterDictType) -> Optional[JournalUsage]:
    """
    The usage of a chat completion, if this dict is one.

    :param document: A part of a response.
    :returns: Its usage, or None if it has no ``usage`` with integer token counts.
    """
    usage = document.get("usage")
    if not isinstance(usage, dict):
        return None
    prompt_tokens = usage.get("prompt_tokens")
    completion_tokens = usage.get("completion_tokens")
    total_tokens = usage.get("total_tokens")
    for count in (prompt_tokens, completion_tokens, total_tokens):
        if not isinstance(count, int):
            return None
    model = document.get("model")
    if not isinstance(model, str):
        model = ""
    retval = JournalUsage(
        model=model,
        prompt_tokens=prompt_tokens,  # type: ignore[arg-type]
        completion_tokens=completion_tokens,  # type: ignore[arg-type]
        total_tokens=total_tokens,  # type: ignore[arg-type]
    )
    return retval


def children_of(document: object) -> Iterator[object]:
    """
    The parts of a response to look in for a completion: a dict's values, a list's items, and JSON in a string.

    :param document: A part of a response.
    :returns: Its parts.
    """
    if isinstance(document, dict):
        yield from document.values()
        return
    if isinstance(document, list):
        yield from document
        return
    if isinstance(document, str) and document.startswith("{"):
        try:
            yield std_json.loads(document)
        except ValueError:
            return


def usage_of(document: object, depth: int = 0) -> Optional[JournalUsage]:
    """
    The usage of the first chat completion in a journaled response.

    An LLMClient's response holds its completion in ``data.completion``, or, in the cli's first contract, in the
    JSON string ``data.body``. The passthrough's response is the completion itself.

    :param document: The response, or a part of it.
    :param depth: How deep ``document`` is in the response.
    :returns: The usage, or None if the response has no completion with usage.
    """
    if depth > MAX_SEARCH_DEPTH:
        return None
    if isinstance(document, dict):
        found = usage_from_dict(document)
        if found is not None:
            return found
    for child in children_of(document):
        found = usage_of(child, depth + 1)
        if found is not None:
            return found
    return None


def request_of(entry: SAMJournal) -> SmarterDictType:
    """
    An entry's serialized request.

    :param entry: The entry.
    :returns: The request, or an empty dict if it isn't one.
    """
    request = entry.request
    if not isinstance(request, dict):
        return {}
    return request


def request_host(request: SmarterDictType) -> str:
    """
    The host that a serialized request was sent to.

    :param request: The request.
    :returns: Its ``HTTP_HOST``, without a port, or empty.
    """
    meta = request.get("META")
    if not isinstance(meta, dict):
        return ""
    host = meta.get("HTTP_HOST")
    if not isinstance(host, str):
        return ""
    retval = host.split(":")[0]
    return retval


def newest_profile(user_id: Optional[int]) -> Optional[UserProfile]:
    """
    A user's profile: the one that pays for the user's prompts when nothing else says which.

    :param user_id: The user's id, or None.
    :returns: The newest profile, or None.
    """
    if user_id is None:
        return None
    retval = UserProfile.objects.filter(user_id=user_id).select_related("account").order_by("-id").first()
    return retval


def is_workbench_entry(entry: SAMJournal, request: SmarterDictType) -> bool:
    """
    Whether an LLMClient's prompt came from the web console's workbench, as the prompt view decides it.

    The workbench prompts on the platform's own host, as the user who is logged in, without an api key.

    :param entry: The prompt's entry.
    :param request: Its serialized request.
    :returns: True for a workbench prompt, whose prompting user pays.
    """
    if entry.user_id is None:
        return False
    if entry.api_key_locator:
        return False
    host = request_host(request)
    if not host:
        return False
    retval = host in smarter_settings.environment_platform_domain
    return retval


def priced_name_of(provider) -> str:
    """
    The provider name whose prices price a Provider's backfilled charges.

    :param provider: The Provider.
    :returns: Its own name, or that of the priced Provider whose API host it calls
        (:func:`smarter.apps.backoffice.provider.pricing.priced_provider_name`).
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.provider.pricing import priced_provider_name

    retval = priced_provider_name(provider) or ""
    return retval


def provider_for(provider_name: str, user_profile: UserProfile):
    """
    The Provider that served a prompt: the one of this name that the user may read, as the prompt's handler chose it.

    :param provider_name: The Provider's name.
    :param user_profile: The profile whose user the handler chose it for.
    :returns: The Provider, or None if there is none.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.provider.services.text_completion.providers import (
        smarter_compatible_client,
    )
    from smarter.common.exceptions import SmarterValueError

    try:
        retval = smarter_compatible_client.get_client_orm_by_provider_name_and_user(
            provider_name=provider_name, user=user_profile.user
        )
    except SmarterValueError:
        return None
    return retval


def caller_locators(user_profile: UserProfile, api_key_locator: str) -> list[str]:
    """
    The locators of who pays for a prompt: the user, the user's account, and the API key that sent it.

    :param user_profile: The profile that pays.
    :param api_key_locator: The locator of the entry's API key, or empty.
    :returns: The locators.
    """
    retval = [user_profile.record_locator, user_profile.account.record_locator]
    if api_key_locator:
        retval.append(api_key_locator)
    return retval


def plan_llmclient_entry(entry: SAMJournal, usage: JournalUsage) -> tuple[Optional[PlannedCharges], str]:
    """
    The charges of an LLMClient's prompt.

    :param entry: The prompt's entry.
    :param usage: The usage of its completion.
    :returns: The plan, or None and the reason why there is none.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.frontoffice.llmclient.models import LLMClient

    if not entry.resource_locator:
        return None, "LLMClient prompt without the LLMClient's locator"
    llmclient_id = locator_id(LLMClient, entry.resource_locator)
    llmclient = None
    if llmclient_id is not None:
        llmclient = LLMClient.objects.filter(id=llmclient_id).select_related("user_profile__account").first()
    if llmclient is None:
        return None, "LLMClient was deleted"
    owner = llmclient.user_profile
    request = request_of(entry)
    payer = owner
    if is_workbench_entry(entry, request):
        payer = newest_profile(entry.user_id) or owner
    provider = provider_for(llmclient.provider, owner)
    if provider is None:
        return None, "the LLMClient's Provider no longer exists"
    locators = [provider.record_locator, llmclient.record_locator]
    locators.extend(caller_locators(payer, entry.api_key_locator))
    plan = PlannedCharges(
        journal_key=entry.key,
        created_at=entry.created_at,  # type: ignore[arg-type]
        provider_name=provider.name,
        priced_as=priced_name_of(provider),
        usage=usage,
        resource_locators=locators,
        already_aggregated=True,
    )
    return plan, ""


def plan_passthrough_entry(entry: SAMJournal, usage: JournalUsage) -> tuple[Optional[PlannedCharges], str]:
    """
    The charges of a prompt that the retired passthrough sent, or None for any other Prompt entry.

    :param entry: The prompt's entry.
    :param usage: The usage of its completion.
    :returns: The plan, or None and the reason why there is none.
    """
    request = request_of(entry)
    path = request.get("path")
    if not isinstance(path, str):
        return None, "Prompt entry without a path"
    match = PASSTHROUGH_PATH.match(path)
    if match is None:
        # e.g. the cli's prompt, which wraps an LLMClient's prompt that has an entry of its own.
        return None, "Prompt entry that isn't the passthrough's"
    user_profile = newest_profile(entry.user_id)
    if user_profile is None:
        return None, "passthrough prompt whose user was deleted"
    provider = provider_for(match.group("provider"), user_profile)
    if provider is None:
        return None, "the passthrough's Provider no longer exists"
    locators = [provider.record_locator]
    locators.extend(caller_locators(user_profile, entry.api_key_locator))
    plan = PlannedCharges(
        journal_key=entry.key,
        created_at=entry.created_at,  # type: ignore[arg-type]
        provider_name=provider.name,
        priced_as=priced_name_of(provider),
        usage=usage,
        resource_locators=locators,
        already_aggregated=False,
    )
    return plan, ""


def prompt_entries(since: Optional[datetime] = None) -> QuerySet[SAMJournal]:
    """
    The journal entries of the prompts that succeeded, oldest first.

    :param since: The first moment, or None for every entry.
    :returns: The entries.
    """
    entries = SAMJournal.objects.filter(
        command=PROMPT_COMMAND, thing__in=[LLMCLIENT_THING, PROMPT_THING], status_code=SUCCESS_STATUS
    )
    if since is not None:
        entries = entries.filter(created_at__gte=since)
    retval = entries.order_by("created_at")
    return retval


def charged_keys(keys: Iterable[str]) -> set[str]:
    """
    The keys of journal entries that already have a charge.

    :param keys: Journal entry keys.
    :returns: The keys that some charge carries.
    """
    rows = Charge.objects.filter(journal_key__in=list(keys)).values_list("journal_key", flat=True).distinct()
    retval: set[str] = set()
    for journal_key in rows:
        if journal_key is not None:
            retval.add(journal_key)
    return retval


def plan_backfill(since: Optional[datetime] = None, batch_size: int = 500) -> BackfillResult:
    """
    Plan the charges of every prompt entry that has none.

    :param since: The first moment to look at, or None for the whole journal.
    :param batch_size: The entries to read at a time.
    :returns: The plan, and why each other entry is skipped.
    """
    result = BackfillResult()
    batch: list[SAMJournal] = []
    for entry in prompt_entries(since).iterator(chunk_size=batch_size):
        batch.append(entry)
        if len(batch) >= batch_size:
            plan_batch(batch, result)
            batch = []
    plan_batch(batch, result)
    return result


def plan_batch(entries: list[SAMJournal], result: BackfillResult) -> None:
    """
    Plan the charges of a batch of entries, into a result.

    :param entries: The entries.
    :param result: The result to add to.
    """
    charged = charged_keys(entry.key for entry in entries)
    for entry in entries:
        result.entries += 1
        if entry.key in charged:
            result.skipped["already charged"] += 1
            continue
        try:
            usage = usage_of(entry.response)
        # pylint: disable=broad-exception-caught
        except Exception as e:
            # e.g. a missing blob of the document.
            logger.warning("can't read the response of journal entry %s: %s", entry.key, e)
            result.skipped["response can't be read"] += 1
            continue
        if usage is None:
            result.skipped["response has no token usage"] += 1
            continue
        if entry.thing == LLMCLIENT_THING:
            plan, reason = plan_llmclient_entry(entry, usage)
        else:
            plan, reason = plan_passthrough_entry(entry, usage)
        if plan is None:
            result.skipped[reason] += 1
            continue
        result.planned.append(plan)


def charges_of_plan(plan: PlannedCharges, count_in_totals: bool, now: datetime) -> list[Charge]:
    """
    The charges of one planned entry, unsaved.

    :param plan: The plan.
    :param count_in_totals: Whether a passthrough prompt's charges are left for the hourly aggregation to count.
    :param now: The time to mark charges aggregated with.
    :returns: One charge per resource.
    """
    cost = LLMPrices.cost_of(
        charge_type=ChargeTypes.PROMPT_COMPLETION.value,
        provider=plan.priced_as or plan.provider_name,
        model=plan.usage.model,
        total_tokens=plan.usage.total_tokens,
        prompt_tokens=plan.usage.prompt_tokens,
        completion_tokens=plan.usage.completion_tokens,
    )
    aggregated_at: Optional[datetime] = now
    if count_in_totals and not plan.already_aggregated:
        aggregated_at = None
    retval: list[Charge] = []
    for resource_locator in plan.resource_locators:
        charge = Charge(
            resource_locator=resource_locator,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            prompt_tokens=plan.usage.prompt_tokens,
            completion_tokens=plan.usage.completion_tokens,
            total_tokens=plan.usage.total_tokens,
            total_cost=Decimal(cost),
            model=plan.usage.model[:255],
            journal_key=plan.journal_key,
            aggregated_at=aggregated_at,
        )
        retval.append(charge)
    return retval


def apply_backfill(result: BackfillResult, count_in_totals: bool = True) -> int:
    """
    Create the planned charges, each entry's in a transaction of its own, at the time of its entry.

    The charges are created without ``Charge.save()``, so that no budget is evaluated for a past prompt, and then
    given their entry's time, which ``bulk_create`` would otherwise replace with the current time.

    :param result: The plan, from :func:`plan_backfill`.
    :param count_in_totals: Whether a passthrough prompt's charges are left for the hourly aggregation to count, so
        that the Provider's totals and budgets include them. False only attributes them.
    :returns: The charges created.
    """
    now = timezone.now()
    created = 0
    for plan in result.planned:
        charges = charges_of_plan(plan, count_in_totals, now)
        with transaction.atomic():
            # another run may have charged the entry since it was planned.
            if Charge.objects.filter(journal_key=plan.journal_key).exists():
                continue
            Charge.objects.bulk_create(charges)
            Charge.objects.filter(journal_key=plan.journal_key).update(created_at=plan.created_at)
        created += len(charges)
    result.charges_created = created
    logger.info("created %s charges for %s journal entries", created, len(result.planned))
    return created


__all__ = [
    "BackfillResult",
    "JournalUsage",
    "PASSTHROUGH_PATH",
    "PlannedCharges",
    "apply_backfill",
    "charged_keys",
    "charges_of_plan",
    "is_workbench_entry",
    "plan_backfill",
    "plan_llmclient_entry",
    "plan_passthrough_entry",
    "prompt_entries",
    "usage_of",
]
