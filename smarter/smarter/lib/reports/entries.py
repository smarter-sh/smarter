"""
The requests of a usage report: journal entries, and who may see them.

Every request that a usage report counts is a :class:`~smarter.lib.journal.models.SAMJournal` entry, which records who
sent it, with which Smarter API key, to which resource, and how it ended. The Proxy's reports
(:mod:`smarter.apps.proxy.reports.usage`) and the resource reports (:mod:`smarter.lib.reports.engine.usage`) filter, count
and page through them with these helpers. Who sees which entries follows :func:`~smarter.lib.reports.scope.usage_scope`.

A history is paged with a keyset, not an offset: the cursor of a page is the time and key of its last request, and
the next page is the requests before it, so that every page costs the same, however deep.
"""

from collections.abc import Iterable
from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone
from typing import Optional

from django.db.models import (
    Count,
    DateTimeField,
    Exists,
    ExpressionWrapper,
    OuterRef,
    Q,
    QuerySet,
)

from smarter.apps.account.models import UserProfile
from smarter.apps.account.reports.charges import api_key_filter_locator
from smarter.lib.journal.enum import SmarterJournalCliCommands, SmarterJournalThings
from smarter.lib.journal.models import SAMJournal
from smarter.lib.journal.retention import retention_cutoff
from smarter.lib.reports.contract import NO_API_KEY, Granularity, UsageScope
from smarter.lib.reports.periods import UsageQueryError, as_date, report_range
from smarter.lib.typing import SmarterDictType

ERROR_STATUS = 400
"""The lowest HTTP status that counts as an error."""

SERVER_ERROR_STATUS = 500
"""The lowest HTTP status of a failure of the platform, or of an LLM provider."""

LIMIT_STATUSES = (402, 429)
"""The HTTP statuses of a spent budget and of too many requests."""

IS_FAILED = Q(status_code__gte=ERROR_STATUS)
"""The condition of the requests that failed, whatever the reason."""

IS_PROMPT_COMMAND = Q(command=SmarterJournalCliCommands.PROMPT.value)
TO_LLMCLIENT = Q(thing=SmarterJournalThings.LLM_CLIENT.value)

IS_OWN_REQUEST = ~IS_PROMPT_COMMAND | TO_LLMCLIENT
"""The condition of the entries that are requests of their own.

A prompt that the cli sends is journaled twice, as the cli's and as the LLMClient's, and a guardrail's check of it once
more: only the LLMClient's counts.
"""

IS_PROMPT = (IS_PROMPT_COMMAND & TO_LLMCLIENT) | Q(command=SmarterJournalCliCommands.PASSTHROUGH.value)
"""The condition of the prompts: those sent to an LLMClient, and those sent to a Proxy."""

ANSWER_INTERVAL = timedelta(seconds=5)
"""The longest time from an LLMClient's answer to the cli's entry of the same prompt, which follows it at once."""

CURSOR_SEPARATOR = "_"
"""Separates the microseconds since the epoch and the entry's key, in a cursor."""


def earliest_day(today: date) -> date:
    """
    The first day whose journal entries are all kept.

    :param today: Today, in UTC.
    :returns: The day after the retention's cutoff.
    """
    cutoff = retention_cutoff()
    retval = min(as_date(cutoff) + timedelta(days=1), today)
    return retval


def journal_range(
    granularity: Granularity, start: Optional[date], end: Optional[date], today: date
) -> tuple[date, date]:
    """
    The range of days that a report of the journal alone covers: no day whose entries may have been deleted.

    :param granularity: The length of the periods.
    :param start: The range's first day, or None for :func:`~smarter.lib.reports.periods.report_range`'s default.
    :param end: The range's last day, or None for today.
    :param today: Today, in UTC.
    :returns: The first and last days. A start before :func:`earliest_day` is moved to it.
    :raises UsageQueryError: if the range ends before it starts, or before the earliest day.
    """
    first_day, last_day = report_range(granularity, start, end, today)
    first_day = max(first_day, earliest_day(today))
    if last_day < first_day:
        raise UsageQueryError("The range ends before the journal's earliest day.")
    return first_day, last_day


def unanswered_cli_prompts() -> Q:
    """
    The condition of the cli's prompts that failed before an LLMClient answered them, e.g. for an invalid API key.

    :data:`IS_OWN_REQUEST` leaves the cli's entry of a prompt out, because the LLMClient's counts. These have no
    LLMClient's entry, so a report of failures counts the cli's. The two entries share no key: an LLMClient's is of the
    same prompt if it failed too, for the same user, within :data:`ANSWER_INTERVAL` before the cli's.

    :returns: The condition.
    """
    answered_at = OuterRef("created_at")
    earliest_answer = ExpressionWrapper(OuterRef("created_at") - ANSWER_INTERVAL, output_field=DateTimeField())
    answers = SAMJournal.objects.filter(
        IS_PROMPT_COMMAND & TO_LLMCLIENT & IS_FAILED,
        user_id=OuterRef("user_id"),
        created_at__lte=answered_at,
        created_at__gte=earliest_answer,
    )
    from_cli = IS_PROMPT_COMMAND & Q(thing=SmarterJournalThings.PROMPT.value)
    retval = from_cli & IS_FAILED & ~Q(Exists(answers))
    return retval


def visible_entries(
    entries: QuerySet[SAMJournal], user_profile: UserProfile, scope: UsageScope
) -> QuerySet[SAMJournal]:
    """
    The entries that a user may see.

    :param entries: The entries.
    :param user_profile: The user's profile.
    :param scope: The user's :func:`~smarter.lib.reports.scope.usage_scope`.
    :returns: The entries.
    """
    if scope == "account":
        account_id = user_profile.account_id  # type: ignore[attr-defined]
        account_users = UserProfile.objects.filter(account_id=account_id).values("user_id")
        return entries.filter(user_id__in=account_users)
    if scope == "own":
        return entries.filter(user_id=user_profile.user_id)  # type: ignore[attr-defined]
    return entries


def entries_of_user(entries: QuerySet[SAMJournal], user: Optional[int]) -> QuerySet[SAMJournal]:
    """
    Only the entries of one user.

    :param entries: The entries.
    :param user: A user's profile id, or None for every entry.
    :returns: The entries; none if the user doesn't exist.
    """
    if user is None:
        return entries
    user_profile = UserProfile.objects.filter(pk=user).first()
    if user_profile is None:
        return entries.none()
    return entries.filter(user_id=user_profile.user_id)  # type: ignore[attr-defined]


def entries_of_api_key(entries: QuerySet[SAMJournal], api_key: Optional[str]) -> QuerySet[SAMJournal]:
    """
    Only the entries of one Smarter API key, or of no key.

    :param entries: The entries.
    :param api_key: A key id, :data:`~smarter.lib.reports.contract.NO_API_KEY`, or None for every entry.
    :returns: The entries.
    :raises UsageQueryError: if the key id is not a UUID.
    """
    if api_key is None:
        return entries
    if api_key == NO_API_KEY:
        return entries.filter(api_key_locator="")
    locator = api_key_filter_locator(api_key)
    return entries.filter(api_key_locator=locator)


def entry_sums() -> SmarterDictType:
    """The aggregates of a set of entries: their requests, and the errors among them."""
    retval: SmarterDictType = {"requests": Count("key"), "errors": Count("key", filter=IS_FAILED)}
    return retval


def entry_counts(entries: QuerySet[SAMJournal], column: str) -> dict[object, tuple[int, int]]:
    """
    The requests and errors of each value of a column.

    :param entries: The entries.
    :param column: The column, e.g. ``user_id``.
    :returns: The requests and errors of each value.
    """
    rows = entries.values(column).annotate(**entry_sums())
    retval: dict[object, tuple[int, int]] = {}
    for row in rows:
        retval[row[column]] = (row["requests"], row["errors"])
    return retval


def first_profiles(user_ids: Iterable[object]) -> dict[object, SmarterDictType]:
    """
    The profile of each of some users: the first, for a user with several.

    :param user_ids: The users' ids.
    :returns: Each user's profile: its ``id``, ``account_id`` and ``user__username``.
    """
    ids = [user_id for user_id in user_ids if user_id is not None]
    rows = (
        UserProfile.objects.filter(user_id__in=ids)
        .order_by("id")
        .values("id", "user_id", "account_id", "user__username")
    )
    retval: dict[object, SmarterDictType] = {}
    for row in rows:
        retval.setdefault(row["user_id"], row)
    return retval


###############################################################################
# Paging, newest first
###############################################################################
def cursor_of(entry: SAMJournal) -> str:
    """
    The cursor after a request: its time, in microseconds since the epoch, and its entry's key.

    :param entry: The last request of a page.
    :returns: The cursor, e.g. ``1796731200000000_3f2a...``.
    """
    created_at: datetime = entry.created_at  # type: ignore[assignment]
    microseconds = round(created_at.timestamp() * 1_000_000)
    return f"{microseconds}{CURSOR_SEPARATOR}{entry.key}"


def parse_cursor(cursor: str) -> tuple[datetime, str]:
    """
    The time and key of a cursor.

    :param cursor: A cursor of :func:`cursor_of`.
    :returns: The time, in UTC, and the key.
    :raises UsageQueryError: if it isn't a cursor.
    """
    microseconds, separator, key = cursor.partition(CURSOR_SEPARATOR)
    if not separator or not microseconds.isdigit() or not key.isalnum():
        raise UsageQueryError("before must be the nextCursor of a page.")
    created_at = datetime.fromtimestamp(int(microseconds) / 1_000_000, tz=dt_timezone.utc)
    return created_at, key


def before(entries: QuerySet[SAMJournal], cursor: Optional[str]) -> QuerySet[SAMJournal]:
    """
    The requests before a cursor, or all of them without one.

    :param entries: The requests.
    :param cursor: The cursor, or None.
    :returns: The requests.
    :raises UsageQueryError: if the cursor is invalid.
    """
    if cursor is None:
        return entries
    created_at, key = parse_cursor(cursor)
    earlier = Q(created_at__lt=created_at)
    same_time_lower_key = Q(created_at=created_at, key__lt=key)
    return entries.filter(earlier | same_time_lower_key)


def page_of(entries: QuerySet[SAMJournal], cursor: Optional[str], limit: int) -> tuple[list[SAMJournal], Optional[str]]:
    """
    A page of requests, newest first, and the cursor of the next page.

    :param entries: The requests.
    :param cursor: The previous page's cursor, or None for the newest.
    :param limit: The most requests of the page.
    :returns: The page's entries, and the cursor of the next page, or None on the last page.
    :raises UsageQueryError: if the cursor is invalid.
    """
    newest_first = before(entries, cursor).order_by("-created_at", "-key")
    # one more than the page, to know whether there is a next page.
    rows = list(newest_first[: limit + 1])
    page_rows = rows[:limit]
    next_cursor: Optional[str] = None
    if len(rows) > limit:
        next_cursor = cursor_of(page_rows[-1])
    return page_rows, next_cursor


__all__ = [
    "CURSOR_SEPARATOR",
    "ANSWER_INTERVAL",
    "ERROR_STATUS",
    "IS_FAILED",
    "IS_OWN_REQUEST",
    "IS_PROMPT",
    "IS_PROMPT_COMMAND",
    "LIMIT_STATUSES",
    "SERVER_ERROR_STATUS",
    "TO_LLMCLIENT",
    "before",
    "cursor_of",
    "earliest_day",
    "entries_of_api_key",
    "entries_of_user",
    "entry_counts",
    "entry_sums",
    "first_profiles",
    "journal_range",
    "page_of",
    "parse_cursor",
    "unanswered_cli_prompts",
    "visible_entries",
]
