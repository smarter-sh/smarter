"""
A Proxy's history: its requests, newest first, a page at a time, as the History tab of its detail shows them.

The requests are the Proxy's journal entries, the same that the usage reports count, and who sees which follows the
same :func:`~smarter.lib.reports.scope.usage_scope`. Each entry's method, path, model and elapsed time are read from
its documents, a page at a time, and its tokens and cost are the request's own charge to the Proxy, which carries
the entry's key.

A Proxy may have forwarded many thousands of requests, so a page is found with a keyset, not an offset: the cursor
of a page is the time and key of its last request, and the next page is the requests before it. Every page costs
the same, however deep.
"""

from decimal import Decimal

from django.db.models import Sum

from smarter.apps.backoffice.proxy.api.web.reports.usage_contract import (
    ProxyHistoryEntry,
    ProxyHistoryPage,
    ProxyHistoryQuery,
)
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.core.account.models import Charge, UserProfile
from smarter.apps.core.account.reports.charges import resolve_api_keys
from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.apps.core.journal.models import SAMJournal
from smarter.apps.core.journal.storage import JournalStorageError
from smarter.lib.reports.entries import (
    ERROR_STATUS,
    cursor_of,
    entries_of_api_key,
    entries_of_user,
    first_profiles,
    page_of,
    parse_cursor,
    visible_entries,
)
from smarter.lib.reports.scope import usage_scope
from smarter.lib.typing import SmarterDictType


def document(entry: SAMJournal, name: str) -> SmarterDictType:
    """
    A document of an entry, or an empty one if it can't be read, e.g. a blob that was pruned.

    :param entry: The entry.
    :param name: ``request`` or ``response``.
    :returns: The document, if it is an object.
    """
    try:
        value = entry.request if name == "request" else entry.response
    except JournalStorageError:
        return {}
    if isinstance(value, dict):
        return value
    return {}


def request_charges(proxy: Proxy, keys: list[str]) -> dict[str, SmarterDictType]:
    """
    The tokens and cost of each of some requests: their charges to the Proxy.

    :param proxy: The Proxy.
    :param keys: The requests' journal keys.
    :returns: Each key's prompt_tokens, completion_tokens, total_tokens and cost.
    """
    charges = Charge.objects.filter(resource_locator=proxy.record_locator, journal_key__in=keys)
    rows = charges.values("journal_key").annotate(
        prompt_token_sum=Sum("prompt_tokens"),
        completion_token_sum=Sum("completion_tokens"),
        token_sum=Sum("total_tokens"),
        cost=Sum("total_cost"),
    )
    retval: dict[str, SmarterDictType] = {}
    for row in rows:
        cost = row["cost"] or Decimal("0")
        journal_key = str(row["journal_key"])
        retval[journal_key] = {
            "prompt_tokens": row["prompt_token_sum"] or 0,
            "completion_tokens": row["completion_token_sum"] or 0,
            "total_tokens": row["token_sum"] or 0,
            "cost": float(cost),
        }
    return retval


def entry_of(
    entry: SAMJournal,
    charges: dict[str, SmarterDictType],
    profiles: dict[object, SmarterDictType],
    api_keys: dict,
) -> ProxyHistoryEntry:
    """
    A request, as an entry of the history.

    :param entry: The request's journal entry.
    :param charges: The tokens and cost of the page's requests, by key: :func:`request_charges`.
    :param profiles: The profiles of the page's users, by user id.
    :param api_keys: The page's Smarter API keys, by record locator.
    :returns: The entry.
    """
    request = document(entry, "request")
    response = document(entry, "response")
    usage = response.get("usage")
    model = ""
    if isinstance(usage, dict) and isinstance(usage.get("model"), str):
        model = usage["model"]
    elapsed = response.get("elapsed")
    elapsed_ms = 0
    if isinstance(elapsed, (int, float)):
        elapsed_ms = round(elapsed * 1000)
    profile = profiles.get(entry.user_id)
    user_profile_id = profile["id"] if profile is not None else None
    username = profile["user__username"] if profile is not None else ""
    api_key = api_keys[entry.api_key_locator or None]
    totals = charges.get(entry.key, {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "cost": 0.0})
    retval = ProxyHistoryEntry(
        id=entry.key,
        created_at=entry.created_at,  # type: ignore[arg-type]
        user_profile_id=user_profile_id,
        username=username,
        key_id=api_key.key_id,
        key_name=api_key.name,
        method=str(request.get("method") or ""),
        path=str(request.get("path") or ""),
        status=entry.status_code,
        model=model,
        elapsed_ms=elapsed_ms,
        **totals,
    )
    return retval


def build_history_page(proxy: Proxy, user_profile: UserProfile, query: ProxyHistoryQuery) -> ProxyHistoryPage:
    """
    A page of a Proxy's history, as a user may see it.

    :param proxy: The Proxy.
    :param user_profile: The user's profile.
    :param query: The page's cursor, size and filters.
    :returns: The page.
    :raises UsageQueryError: if the query can't be answered, e.g. an invalid cursor or API key.
    """
    scope = usage_scope(user_profile)
    entries = SAMJournal.objects.filter(
        resource_locator=proxy.record_locator,
        thing=SmarterJournalThings.PROXY.value,
        command=SmarterJournalCliCommands.PASSTHROUGH.value,
    )
    entries = visible_entries(entries, user_profile, scope)
    entries = entries_of_user(entries, query.user)
    entries = entries_of_api_key(entries, query.api_key)
    if query.errors_only:
        entries = entries.filter(status_code__gte=ERROR_STATUS)
    page_rows, next_cursor = page_of(entries, query.before, query.limit)
    keys = [entry.key for entry in page_rows]
    charges = request_charges(proxy, keys)
    profiles = first_profiles(entry.user_id for entry in page_rows)
    api_keys = resolve_api_keys(entry.api_key_locator or None for entry in page_rows)
    history_entries = [entry_of(entry, charges, profiles, api_keys) for entry in page_rows]
    page = ProxyHistoryPage(
        proxy_id=proxy.pk,
        proxy_name=proxy.name,
        scope=scope,
        entries=history_entries,
        next_cursor=next_cursor,
    )
    return page


__all__ = ["build_history_page", "cursor_of", "document", "parse_cursor", "request_charges"]
"""``cursor_of`` and ``parse_cursor`` are :mod:`smarter.lib.reports.entries`'s, which every resource's history shares."""
