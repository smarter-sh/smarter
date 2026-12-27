"""
The errors report: the requests to Smarter that failed.

:func:`build_errors_report` counts the requests of a range of days that failed, and what share of all requests they are,
by period, command, user and account. :func:`build_failed_requests_page` lists them one by one, the newest first, with
the reason that each caller was given.

A request failed if its journal entry (:class:`~smarter.apps.core.journal.models.SAMJournal`) has an HTTP status of 400
or more. So:

- the journal is written only while the ``ENABLE_JOURNAL`` switch is on, and kept for
  ``SMARTER_PLATFORM_JOURNAL_RETENTION_MONTHS`` months;
- a background task or an email that failed isn't a request, and isn't counted;
- a request that nobody signed in for, e.g. with an invalid API key, belongs to no user. Only a superuser sees those.

The statuses are sorted into the four reasons of :data:`~smarter.apps.core.account.api.web.reports.contract.ErrorGroup`.
The class of an error is in its entry's compressed response, so it is read only for the requests of a page, and isn't
counted.

Who sees which requests follows :func:`~smarter.apps.core.account.reports.scope.usage_scope`. An error's message may
quote what the caller sent, so a page shows it to those who may see the caller's requests, and to nobody else. It never
has a stack trace.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Optional

from django.db.models import Count, Q, QuerySet

from smarter.apps.core.account.api.web.reports.contract import (
    ErrorAccount,
    ErrorCommand,
    ErrorCounts,
    ErrorGroup,
    ErrorPeriod,
    ErrorsKind,
    ErrorsQuery,
    ErrorsReport,
    ErrorStatusCount,
    ErrorUser,
    FailedRequest,
    FailedRequestsPage,
    FailedRequestsQuery,
)
from smarter.apps.core.account.models import Account, UserProfile
from smarter.apps.core.account.reports.engine.resources import (
    ResolvedResource,
    resolve_resources,
)
from smarter.apps.core.account.reports.entries import (
    ERROR_STATUS,
    IS_FAILED,
    IS_OWN_REQUEST,
    IS_PROMPT,
    LIMIT_STATUSES,
    SERVER_ERROR_STATUS,
    earliest_day,
    first_profiles,
    journal_range,
    page_of,
    unanswered_cli_prompts,
    visible_entries,
)
from smarter.apps.core.account.reports.scope import usage_scope
from smarter.apps.core.journal.messages import JournalFailure, journal_failure
from smarter.apps.core.journal.models import SAMJournal
from smarter.lib.django.waffle import SmarterWaffleSwitches, switch_is_active
from smarter.lib.reports.contract import UsageScope
from smarter.lib.reports.periods import (
    TRUNCATE,
    as_date,
    period_starts,
    range_bounds,
    today_utc,
)
from smarter.lib.typing import SmarterDictType

SIGN_IN_STATUSES = (401, 403)
"""The HTTP statuses of a caller who isn't signed in, or may not do what they asked for."""

GROUP_CONDITIONS: dict[ErrorGroup, Q] = {
    "sign_in": Q(status_code__in=SIGN_IN_STATUSES),
    "limits": Q(status_code__in=LIMIT_STATUSES),
    "rejected": IS_FAILED
    & Q(status_code__lt=SERVER_ERROR_STATUS)
    & ~Q(status_code__in=SIGN_IN_STATUSES + LIMIT_STATUSES),
    "server": Q(status_code__gte=SERVER_ERROR_STATUS),
}
"""The condition of the failed requests of each reason, as :func:`group_of` sorts them."""


def group_of(status_code: int) -> Optional[ErrorGroup]:
    """
    Return the group of a request's HTTP status: which of the four reasons it failed for.

    :param status_code: Its HTTP status.
    :returns: The reason, or None if it didn't fail.
    """
    if status_code < ERROR_STATUS:
        return None
    if status_code >= SERVER_ERROR_STATUS:
        return "server"
    if status_code in SIGN_IN_STATUSES:
        return "sign_in"
    if status_code in LIMIT_STATUSES:
        return "limits"
    return "rejected"


###############################################################################
# The requests
###############################################################################
def entries_of_kind(entries: QuerySet[SAMJournal], kind: ErrorsKind) -> QuerySet[SAMJournal]:
    """
    Return the requests of a kind: the prompts, the commands, or both.

    :param entries: The entries.
    :param kind: Which to keep.
    :returns: The entries. A request that is journaled more than once counts once, and a cli's prompt that failed before
        an LLMClient answered it counts too.
    """
    unanswered = unanswered_cli_prompts()
    if kind == "prompts":
        return entries.filter((IS_OWN_REQUEST & IS_PROMPT) | unanswered)
    if kind == "commands":
        return entries.filter(IS_OWN_REQUEST).exclude(IS_PROMPT)
    return entries.filter(IS_OWN_REQUEST | unanswered)


def requests_of(
    user_profile: UserProfile, scope: UsageScope, kind: ErrorsKind, entries: QuerySet[SAMJournal]
) -> QuerySet[SAMJournal]:
    """
    Return the requests that a report covers.

    :param user_profile: The signed-in user's profile.
    :param scope: The user's :func:`~smarter.apps.core.account.reports.scope.usage_scope`.
    :param kind: Which requests.
    :param entries: The range's entries.
    :returns: Those that the user may see.
    """
    visible = visible_entries(entries, user_profile, scope)
    retval = entries_of_kind(visible, kind)
    return retval


###############################################################################
# Counting them
###############################################################################
@dataclass
class ErrorTally:
    """
    A count of requests by HTTP status, from which a row of the report is made.

    A row can combine several counts, e.g. an account's is that of all of its users, so the tallies can be added.
    """

    statuses: dict[int, int] = field(default_factory=dict)

    def add(self, status_code: int, requests: int) -> None:
        """
        Count some requests.

        :param status_code: Their HTTP status.
        :param requests: How many there are.
        """
        self.statuses[status_code] = self.statuses.get(status_code, 0) + requests

    def add_all(self, other: "ErrorTally") -> None:
        """
        Count the requests of another tally too.

        :param other: The other.
        """
        for status_code, requests in other.statuses.items():
            self.add(status_code, requests)

    @property
    def errors(self) -> int:
        """Return the number of the requests that failed."""
        retval = sum(status.errors for status in self.failed_statuses())
        return retval

    def failed_statuses(self) -> list[ErrorStatusCount]:
        """
        Return the statuses of the requests that failed.

        :returns: Each status of 400 or more, with its count, the most frequent first.
        """
        retval: list[ErrorStatusCount] = []
        for status_code, requests in self.statuses.items():
            if status_code >= ERROR_STATUS:
                retval.append(ErrorStatusCount(status_code=status_code, errors=requests))
        retval.sort(key=lambda row: (-row.errors, row.status_code))
        return retval

    def counts(self) -> dict[str, int]:
        """
        Return the counts as the fields of an :class:`~smarter.apps.core.account.api.web.reports.contract.ErrorCounts`.

        :returns: The fields, to pass to the constructor of a row's model.
        """
        retval = {name: 0 for name in ErrorCounts.model_fields}
        for status_code, requests in self.statuses.items():
            retval["requests"] += requests
            group = group_of(status_code)
            if group is not None:
                retval["errors"] += requests
                retval[group] += requests
        return retval


def tally_by(entries: QuerySet[SAMJournal], column: str) -> dict[object, ErrorTally]:
    """
    Return the requests of each value of a column, counted by HTTP status.

    :param entries: The entries.
    :param column: The column, e.g. ``user_id``.
    :returns: Each value's tally.
    """
    # order_by() drops any order that the grouping would otherwise include.
    rows = entries.values(column, "status_code").annotate(requests=Count("key")).order_by()
    retval: dict[object, ErrorTally] = {}
    for row in rows:
        tally = retval.setdefault(row[column], ErrorTally())
        tally.add(row["status_code"], row["requests"])
    return retval


###############################################################################
# The report's parts
###############################################################################
def command_errors(entries: QuerySet[SAMJournal]) -> list[ErrorCommand]:
    """
    Return the errors of each command of each kind of resource.

    The journal has some kinds in two spellings, e.g. ``Account`` and ``account``, which the database groups as one.

    :param entries: The entries.
    :returns: The commands that had an error, the most errors first.
    """
    rows = entries.values("thing", "command", "status_code").annotate(requests=Count("key")).order_by()
    names: dict[tuple[str, str], tuple[str, str]] = {}
    tallies: dict[tuple[str, str], ErrorTally] = {}
    for row in rows:
        spelled = (row["thing"], row["command"])
        key = (row["thing"].casefold(), row["command"].casefold())
        # the spelling with the capitals sorts first.
        names[key] = min(spelled, names.get(key, spelled))
        tally = tallies.setdefault(key, ErrorTally())
        tally.add(row["status_code"], row["requests"])
    retval: list[ErrorCommand] = []
    for key, tally in tallies.items():
        statuses = tally.failed_statuses()
        if not statuses:
            continue
        thing, command = names[key]
        retval.append(ErrorCommand(thing=thing, command=command, statuses=statuses, **tally.counts()))
    retval.sort(key=lambda row: (-row.errors, row.thing, row.command))
    return retval


def user_errors(tallies: dict[object, ErrorTally], profiles: dict[object, SmarterDictType]) -> list[ErrorUser]:
    """
    Return the errors of each user.

    :param tallies: Each user id's requests.
    :param profiles: Each user id's profile.
    :returns: The users who had an error, the most errors first. The requests of nobody have a null id.
    """
    retval: list[ErrorUser] = []
    for user_id, tally in tallies.items():
        if not tally.errors:
            continue
        profile = profiles.get(user_id, {})
        row = ErrorUser(user_profile_id=profile.get("id"), username=profile.get("user__username", ""), **tally.counts())
        retval.append(row)
    retval.sort(key=lambda row: (-row.errors, row.username))
    return retval


def account_errors(tallies: dict[object, ErrorTally], profiles: dict[object, SmarterDictType]) -> list[ErrorAccount]:
    """
    Return the errors of each account: those of its users.

    :param tallies: Each user id's requests.
    :param profiles: Each user id's profile.
    :returns: The accounts that had an error, the most errors first. The requests of nobody have a null id.
    """
    by_account: dict[Optional[int], ErrorTally] = {}
    users: dict[Optional[int], int] = {}
    for user_id, tally in tallies.items():
        account_id = profiles.get(user_id, {}).get("account_id")
        by_account.setdefault(account_id, ErrorTally()).add_all(tally)
        if user_id is not None and tally.errors:
            users[account_id] = users.get(account_id, 0) + 1
    ids = [account_id for account_id in by_account if account_id is not None]
    accounts = Account.objects.in_bulk(ids)
    retval: list[ErrorAccount] = []
    for account_id, tally in by_account.items():
        if not tally.errors:
            continue
        account = accounts.get(account_id)
        row = ErrorAccount(
            account_id=account_id,
            account_number=(account.account_number or "") if account is not None else "",
            company_name=(account.company_name or "") if account is not None else "",
            users=users.get(account_id, 0),
            **tally.counts(),
        )
        retval.append(row)
    retval.sort(key=lambda row: (-row.errors, row.company_name))
    return retval


def build_errors_report(user_profile: UserProfile, query: ErrorsQuery) -> ErrorsReport:
    """
    Build the errors report: the requests of a range of days that failed, counted.

    :param user_profile: The signed-in user's profile.
    :param query: The report's query.
    :returns: The report, of the requests that the user may see.
    :raises UsageQueryError: if the range can't be reported.
    """
    today = today_utc()
    start, end = journal_range(query.granularity, query.start, query.end, today)
    starts = period_starts(query.granularity, start, end)
    first_time, after_last_time = range_bounds(start, end)
    scope = usage_scope(user_profile)
    in_range = SAMJournal.objects.filter(created_at__gte=first_time, created_at__lt=after_last_time)
    entries = requests_of(user_profile, scope, query.kind, in_range)

    truncate = TRUNCATE[query.granularity]
    by_period = tally_by(entries.annotate(period=truncate("created_at")), "period")
    by_start = {as_date(period): tally for period, tally in by_period.items()}  # type: ignore[arg-type]
    totals = ErrorTally()
    periods: list[ErrorPeriod] = []
    for first_day in starts:
        tally = by_start.get(first_day, ErrorTally())
        totals.add_all(tally)
        periods.append(ErrorPeriod(start=first_day, **tally.counts()))

    by_user = tally_by(entries, "user_id")
    profiles = first_profiles(by_user)
    accounts: list[ErrorAccount] = []
    if scope == "all":
        accounts = account_errors(by_user, profiles)
    report = ErrorsReport(
        scope=scope,
        kind=query.kind,
        granularity=query.granularity,
        start=start,
        end=end,
        earliest=earliest_day(today),
        journal_enabled=switch_is_active(SmarterWaffleSwitches.ENABLE_JOURNAL),
        totals=ErrorCounts(**totals.counts()),
        periods=periods,
        commands=command_errors(entries),
        users=user_errors(by_user, profiles),
        accounts=accounts,
    )
    return report


###############################################################################
# The requests one by one
###############################################################################
def failure_of(entry: SAMJournal) -> JournalFailure:
    """
    Return the error that a failed request was answered with.

    :param entry: Its journal entry.
    :returns: The error's class and message.
    """
    retval = journal_failure(entry.response)
    return retval


def failed_requests(entries: Iterable[SAMJournal]) -> list[FailedRequest]:
    """
    Some failed requests, with their users' and resources' names, and their errors.

    :param entries: Their journal entries.
    :returns: A row per request.
    """
    rows = list(entries)
    profiles = first_profiles(row.user_id for row in rows)
    resources = resolve_resources(row.resource_locator for row in rows)
    nothing = ResolvedResource(kind="", resource_id=None, name="")
    retval: list[FailedRequest] = []
    for row in rows:
        profile = profiles.get(row.user_id, {})
        resource = resources.get(row.resource_locator, nothing)
        failure = failure_of(row)
        request = FailedRequest(
            key=row.key,
            created_at=row.created_at,  # type: ignore[arg-type]
            user_profile_id=profile.get("id"),
            username=profile.get("user__username", ""),
            thing=row.thing,
            command=row.command,
            resource_kind=resource.kind,
            resource_name=resource.name,
            status_code=row.status_code,
            error_class=failure.error_class,
            message=failure.message,
        )
        retval.append(request)
    return retval


def build_failed_requests_page(user_profile: UserProfile, query: FailedRequestsQuery) -> FailedRequestsPage:
    """
    Return a page of the requests of a range of days that failed, the newest first.

    :param user_profile: The signed-in user's profile.
    :param query: The page's query.
    :returns: The page, of the requests that the user may see.
    :raises UsageQueryError: if the range, or the cursor, is invalid.
    """
    start, end = journal_range("day", query.start, query.end, today_utc())
    first_time, after_last_time = range_bounds(start, end)
    scope = usage_scope(user_profile)
    failed = SAMJournal.objects.filter(IS_FAILED, created_at__gte=first_time, created_at__lt=after_last_time)
    if query.group is not None:
        failed = failed.filter(GROUP_CONDITIONS[query.group])
    entries = requests_of(user_profile, scope, query.kind, failed)
    rows, next_cursor = page_of(entries, query.before, query.limit)
    retval = FailedRequestsPage(scope=scope, requests=failed_requests(rows), next_cursor=next_cursor)
    return retval


__all__ = [
    "GROUP_CONDITIONS",
    "SIGN_IN_STATUSES",
    "build_errors_report",
    "build_failed_requests_page",
    "entries_of_kind",
    "group_of",
]
