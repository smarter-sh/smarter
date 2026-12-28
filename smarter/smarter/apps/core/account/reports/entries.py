"""
Journal entries in reports: how a usage report finds, counts and pages the requests that it covers.

Every request that a usage report counts is a :class:`~smarter.apps.core.journal.models.SAMJournal` entry. The entry
records who sent the request, with which Smarter API key, to which resource, and how it ended. The reports of Proxies
(:mod:`smarter.apps.backoffice.proxy.reports.usage`) and of all other resources
(:mod:`smarter.apps.core.account.reports.engine.usage`) use the functions of this module, so they count requests by the
same rules.

**What it provides**

- **Visibility**: :func:`visible_entries` restricts entries to those that the reader may see, by the reader's
  :func:`~smarter.apps.core.account.reports.scope.usage_scope`.
- **Filters**: :func:`entries_of_user` and :func:`entries_of_api_key`, and the conditions :data:`IS_FAILED`,
  :data:`IS_PROMPT` and :data:`IS_OWN_REQUEST`.
- **Counts**: :func:`entry_counts` counts requests and errors by the values of a column, and
  :func:`entry_account_counts` counts them by account.
- **Range**: :func:`journal_range` keeps a report from starting on a day whose entries may have been deleted.
- **Paging**: :func:`page_of` returns one page of a history, newest first.

**How paging works**

A history is paged by a keyset instead of an offset. The cursor of a page contains the time and the key of the page's
last request, and the next page contains the requests before it. The database therefore never reads the rows that it
skips, and page 1,000 takes no longer than page 1:

.. code-block:: python

   newest, cursor = page_of(entries, None, 50)
   cursor  # "1796731200000000_3f2a...", or None if there are no more requests
   older, cursor = page_of(entries, cursor, 50)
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
from smarter_types import SAMKinds

from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.apps.core.journal.models import SAMJournal
from smarter.apps.core.journal.retention import retention_cutoff
from smarter.apps.core.platform.sam import registry
from smarter.lib.reports.contract import NO_API_KEY, Granularity, UsageScope
from smarter.lib.reports.periods import UsageQueryError, as_date, report_range
from smarter.lib.typing import SmarterDictType

from .charges import (
    api_key_filter_locator,
    api_key_id,
    api_key_locator,
)

ERROR_STATUS = 400
"""The lowest HTTP status that counts as an error."""

SERVER_ERROR_STATUS = 500
"""The lowest HTTP status of a failure of the platform, or of an LLM provider."""

LIMIT_STATUSES = (402, 429)
"""The HTTP statuses of requests that were refused because of a limit: an exhausted budget, or too many requests."""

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
"""
The longest time that can pass between an LLMClient's answer and the cli's own journal entry of the same prompt.

The cli's entry is written immediately after the answer, so a later entry belongs to another prompt.
"""

CURSOR_SEPARATOR = "_"
"""The character that separates the two parts of a cursor: the microseconds since the epoch, and the entry's key."""


def earliest_day(today: date) -> date:
    """
    Return the first day whose journal entries are guaranteed to be complete.

    :param today: Today's date, in UTC.
    :returns: The day after the retention cutoff, but never a day after ``today``.
    """
    cutoff = retention_cutoff()
    retval = min(as_date(cutoff) + timedelta(days=1), today)
    return retval


def journal_range(
    granularity: Granularity, start: Optional[date], end: Optional[date], today: date
) -> tuple[date, date]:
    """
    Return the range of days for a report that reads only the journal, without days whose entries may have been deleted.

    :param granularity: The length of the periods.
    :param start: The range's first day, or None for the default of :func:`~smarter.lib.reports.periods.report_range`.
    :param end: The range's last day, or None for today.
    :param today: Today's date, in UTC.
    :returns: The first and last days. A start before :func:`earliest_day` is replaced with that day.
    :raises UsageQueryError: If the range ends before it starts, or before the earliest day.
    """
    first_day, last_day = report_range(granularity, start, end, today)
    first_day = max(first_day, earliest_day(today))
    if last_day < first_day:
        raise UsageQueryError("The range ends before the journal's earliest day.")
    return first_day, last_day


def unanswered_cli_prompts() -> Q:
    """
    Return the condition that selects the CLI's prompts that failed before they reached an LLMClient.

    A prompt from the CLI is normally journaled twice, for the CLI and for the LLMClient. :data:`IS_OWN_REQUEST`
    excludes the CLI's entry, so that the prompt counts once. A prompt that was rejected earlier, for example because of
    an invalid API key, has only the CLI's entry, and a report of failures must include it.

    The two entries have no key in common. This condition treats an LLMClient's entry as the same prompt if it also
    failed, belongs to the same user, and was created at most :data:`ANSWER_INTERVAL` before the CLI's entry.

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
    Restrict journal entries to those that a user may see.

    An account's administrator sees the requests of the account's members, except those that a member sent with a
    Smarter API key of another account. A user can belong to several accounts, such as a company's IT staff who belong
    to each department. Such a user has an API key in each account, and each request belongs to the account of its key.
    A request without a key, or with a key that was deleted, is visible in every account of its user.

    :param entries: The entries.
    :param user_profile: The user's profile.
    :param scope: The user's :func:`~smarter.apps.core.account.reports.scope.usage_scope`.
    :returns: The entries that the user may see.
    """
    if scope == "account":
        account_id = user_profile.account_id  # type: ignore[attr-defined]
        account_users = UserProfile.objects.filter(account_id=account_id).values("user_id")
        members_entries = entries.filter(user_id__in=account_users)
        other_accounts_keys = other_accounts_api_key_locators(account_id)
        retval = members_entries.exclude(api_key_locator__in=other_accounts_keys)
        return retval
    if scope == "own":
        return entries.filter(user_id=user_profile.user_id)  # type: ignore[attr-defined]
    return entries


def other_accounts_api_key_locators(account_id: int) -> list[str]:
    """
    Return the record locators of the Smarter API keys that an account's members hold in their other accounts.

    :param account_id: The account's id.
    :returns: The record locators, in the format in which journal entries store them.
    """
    account_users = UserProfile.objects.filter(account_id=account_id).values("user_id")
    # the drf app is built on this one, so its model comes from the registry.
    smarter_auth_token_model = registry.get_model(SAMKinds.AUTH_TOKEN_V2.value)
    other_keys = smarter_auth_token_model._default_manager.filter(user_profile__user_id__in=account_users)
    other_keys = other_keys.exclude(user_profile__account_id=account_id)
    key_ids = other_keys.values_list("key_id", flat=True)
    retval = [api_key_locator(str(key_id)) for key_id in key_ids]
    return retval


def api_key_accounts(record_locators: Iterable[str]) -> dict[str, int]:
    """
    Return the account to which each Smarter API key belongs.

    :param record_locators: The API keys' record locators, as journal entries store them.
    :returns: The account's id, by record locator. A deleted key is omitted.
    """
    locators_by_key_id: dict[str, str] = {}
    for record_locator in record_locators:
        key_id = api_key_id(record_locator)
        if key_id is not None:
            locators_by_key_id[key_id] = record_locator
    # the drf app is built on this one, so its model comes from the registry.
    smarter_auth_token_model = registry.get_model(SAMKinds.AUTH_TOKEN_V2.value)
    keys = smarter_auth_token_model._default_manager.filter(key_id__in=list(locators_by_key_id))
    key_rows = keys.values("key_id", "user_profile__account_id")
    retval: dict[str, int] = {}
    for row in key_rows:
        record_locator = locators_by_key_id[str(row["key_id"])]
        retval[record_locator] = row["user_profile__account_id"]
    return retval


def entry_account_counts(entries: QuerySet[SAMJournal]) -> dict[Optional[int], tuple[int, int]]:
    """
    Count the requests and the errors of each account.

    A request belongs to the account of the Smarter API key that sent it. A request without a key, or with a deleted
    key, belongs to the account of its user. If the user belongs to several accounts, it is that of the user's oldest
    profile.

    :param entries: The journal entries.
    :returns: The number of requests and the number of errors, by account id. The key None contains the requests that
        belong to no account, because they have neither an API key nor a user.
    """
    grouped_entries = entries.values("user_id", "api_key_locator").annotate(**entry_sums())
    rows: list[SmarterDictType] = [dict(row) for row in grouped_entries]
    locators = [row["api_key_locator"] for row in rows if row["api_key_locator"]]
    key_accounts = api_key_accounts(locators)
    profiles = first_profiles(row["user_id"] for row in rows)
    retval: dict[Optional[int], tuple[int, int]] = {}
    for row in rows:
        account_id = key_accounts.get(row["api_key_locator"])
        if account_id is None:
            profile = profiles.get(row["user_id"])
            if profile is not None:
                account_id = profile["account_id"]
        previous_requests, previous_errors = retval.get(account_id, (0, 0))
        retval[account_id] = (previous_requests + row["requests"], previous_errors + row["errors"])
    return retval


def entries_of_user(entries: QuerySet[SAMJournal], user: Optional[int]) -> QuerySet[SAMJournal]:
    """
    Restrict journal entries to those of one user.

    :param entries: The journal entries.
    :param user: The id of the user's profile, or None for the entries of every user.
    :returns: The entries of the user, from all of their accounts. The result is empty if the profile does not exist.
    """
    if user is None:
        return entries
    user_profile = UserProfile.objects.filter(pk=user).first()
    if user_profile is None:
        return entries.none()
    return entries.filter(user_id=user_profile.user_id)  # type: ignore[attr-defined]


def entries_of_api_key(entries: QuerySet[SAMJournal], api_key: Optional[str]) -> QuerySet[SAMJournal]:
    """
    Restrict journal entries to the requests that one Smarter API key sent, or that were sent without a key.

    :param entries: The journal entries.
    :param api_key: The ``key_id`` of the API key, :data:`~smarter.lib.reports.contract.NO_API_KEY` for the requests
        without a key, or None for every entry.
    :returns: The entries.
    :raises UsageQueryError: If ``api_key`` is not a valid UUID.
    """
    if api_key is None:
        return entries
    if api_key == NO_API_KEY:
        return entries.filter(api_key_locator="")
    locator = api_key_filter_locator(api_key)
    return entries.filter(api_key_locator=locator)


def entry_sums() -> SmarterDictType:
    """
    Return the aggregates that count a set of journal entries.

    :returns: The keyword arguments for ``aggregate()`` or ``annotate()``: ``requests``, and ``errors``, the number of
        requests that failed.
    """
    retval: SmarterDictType = {"requests": Count("key"), "errors": Count("key", filter=IS_FAILED)}
    return retval


def entry_counts(entries: QuerySet[SAMJournal], column: str) -> dict[object, tuple[int, int]]:
    """
    Count the requests and the errors for each value of a column.

    :param entries: The journal entries.
    :param column: The column, such as ``user_id``.
    :returns: The number of requests and the number of errors, by value.
    """
    rows = entries.values(column).annotate(**entry_sums())
    retval: dict[object, tuple[int, int]] = {}
    for row in rows:
        retval[row[column]] = (row["requests"], row["errors"])
    return retval


def first_profiles(user_ids: Iterable[object]) -> dict[object, SmarterDictType]:
    """
    Return the profile of each user.

    For a user with several, it is the oldest.

    :param user_ids: The users' ids. None is ignored.
    :returns: The profile's ``id``, ``account_id`` and ``user__username``, by user id. A user without a profile is
        omitted.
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
    Return the cursor of the page that follows a request.

    :param entry: The last request of a page.
    :returns: The request's time, in microseconds since the epoch, and its key, such as ``1796731200000000_3f2a...``.
    """
    created_at: datetime = entry.created_at  # type: ignore[assignment]
    microseconds = round(created_at.timestamp() * 1_000_000)
    return f"{microseconds}{CURSOR_SEPARATOR}{entry.key}"


def parse_cursor(cursor: str) -> tuple[datetime, str]:
    """
    Parse a cursor into the time and the key of a request.

    :param cursor: A cursor from :func:`cursor_of`.
    :returns: The time, in UTC, and the key.
    :raises UsageQueryError: If the cursor is malformed.
    """
    microseconds, separator, key = cursor.partition(CURSOR_SEPARATOR)
    if not separator or not microseconds.isdigit() or not key.isalnum():
        raise UsageQueryError("before must be the nextCursor of a page.")
    created_at = datetime.fromtimestamp(int(microseconds) / 1_000_000, tz=dt_timezone.utc)
    return created_at, key


def before(entries: QuerySet[SAMJournal], cursor: Optional[str]) -> QuerySet[SAMJournal]:
    """
    Restrict requests to those before a cursor.

    :param entries: The requests.
    :param cursor: The cursor, or None for all requests.
    :returns: The requests that are older than the cursor's, or equally old with a lower key.
    :raises UsageQueryError: If the cursor is malformed.
    """
    if cursor is None:
        return entries
    created_at, key = parse_cursor(cursor)
    earlier = Q(created_at__lt=created_at)
    same_time_lower_key = Q(created_at=created_at, key__lt=key)
    return entries.filter(earlier | same_time_lower_key)


def page_of(entries: QuerySet[SAMJournal], cursor: Optional[str], limit: int) -> tuple[list[SAMJournal], Optional[str]]:
    """
    Return a page of requests, newest first, and the cursor of the next page.

    :param entries: The requests.
    :param cursor: The cursor that the previous page returned, or None for the first page.
    :param limit: The maximum number of requests on the page.
    :returns: The page's entries, and the cursor of the next page, or None if this is the last page.
    :raises UsageQueryError: If the cursor is malformed.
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
    "api_key_accounts",
    "before",
    "cursor_of",
    "earliest_day",
    "entries_of_api_key",
    "entries_of_user",
    "entry_account_counts",
    "entry_counts",
    "entry_sums",
    "first_profiles",
    "journal_range",
    "other_accounts_api_key_locators",
    "page_of",
    "parse_cursor",
    "unanswered_cli_prompts",
    "visible_entries",
]
