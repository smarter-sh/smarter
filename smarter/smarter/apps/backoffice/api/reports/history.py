"""
The cli's history: its commands one by one, newest first, a page at a time.

Each row is one journal entry of :func:`~smarter.apps.backoffice.api.reports.usage.cli_entries`: when, who, with which
Smarter API key, the kind of resource and the command, its HTTP status, the resource that it acted on, and its message,
or its error. A page is read with a keyset cursor (:mod:`smarter.apps.core.account.reports.entries`), so that the
thousandth page opens as fast as the first, and can be narrowed to a user, a key, a command, a kind, a resource, the
failures, or the changes.
"""

from smarter.apps.backoffice.api.web.cli.reports.contract import (
    CliHistoryEntry,
    CliHistoryPage,
    CliHistoryQuery,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.reports.charges import resolve_api_keys
from smarter.apps.core.account.reports.engine.resources import resolve_resources
from smarter.apps.core.account.reports.entries import (
    ERROR_STATUS,
    first_profiles,
    page_of,
)
from smarter.apps.core.account.reports.scope import usage_scope
from smarter.apps.core.journal.messages import journal_message
from smarter.apps.core.journal.models import SAMJournal

from .usage import (
    ANONYMOUS_USERNAME,
    CHANGE_COMMANDS,
    filtered_entries,
    scoped_cli_entries,
)


def history_entries(rows: list[SAMJournal]) -> list[CliHistoryEntry]:
    """
    Return a page's rows, with their users', keys' and resources' names, and their messages.

    :param rows: The page's journal entries.
    :returns: One row per entry.
    """
    profiles = first_profiles(row.user_id for row in rows)
    api_keys = resolve_api_keys(row.api_key_locator or None for row in rows)
    resources = resolve_resources(row.resource_locator for row in rows)
    retval: list[CliHistoryEntry] = []
    for row in rows:
        profile = profiles.get(row.user_id)
        user_profile_id = None
        username = ANONYMOUS_USERNAME
        if profile is not None:
            user_profile_id = profile["id"]
            username = profile["user__username"]
        api_key = api_keys[row.api_key_locator or None]
        target_kind = ""
        target_name = ""
        if row.resource_locator:
            resource = resources[row.resource_locator]
            target_kind = resource.kind
            target_name = resource.name
        retval.append(
            CliHistoryEntry(
                id=row.key,
                created_at=row.created_at,  # type: ignore[arg-type]
                user_profile_id=user_profile_id,
                username=username,
                key_id=api_key.key_id,
                key_name=api_key.name,
                thing=row.thing,
                command=row.command,
                status=row.status_code,
                target_kind=target_kind,
                target_name=target_name,
                target_locator=row.resource_locator,
                message=journal_message(row.response),
            )
        )
    return retval


def build_history_page(user_profile: UserProfile, query: CliHistoryQuery) -> CliHistoryPage:
    """
    Return a page of the cli's history, newest first, as a user may see it.

    :param user_profile: The user's profile.
    :param query: The page's cursor, size and filters.
    :returns: The page.
    :raises UsageQueryError: if the cursor, or the key id, is invalid.
    """
    scope = usage_scope(user_profile)
    visible = scoped_cli_entries(user_profile, scope)
    entries = filtered_entries(visible, query.user, query.api_key, query.command, query.thing)
    if query.resource:
        entries = entries.filter(resource_locator=query.resource)
    if query.errors_only:
        entries = entries.filter(status_code__gte=ERROR_STATUS)
    if query.changes_only:
        entries = entries.filter(command__in=CHANGE_COMMANDS)
    rows, next_cursor = page_of(entries, query.before, query.limit)
    retval = CliHistoryPage(scope=scope, entries=history_entries(rows), next_cursor=next_cursor)
    return retval


__all__ = ["build_history_page", "history_entries"]
