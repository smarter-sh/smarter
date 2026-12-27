"""
The cli's usage report: its commands over time, who sent them, with which keys, what failed, and what they changed.

Nothing is recorded for the report alone. Every command of the cli (``api/v1/cli``) is a journal entry
(:class:`~smarter.apps.core.journal.models.SAMJournal`): who sent it, with which Smarter API key, the kind of resource
(``thing``) and the command, its HTTP status, and the resource that it acted on (``resource_locator``), for the commands
that act on one. :func:`cli_entries` says which entries are the cli's.

The report is built by :func:`build_usage_report`:

- totals and periods: the commands, the failures, and the users, keys and accounts that sent them, per day, week, month
  or year, with each period's commands by name and its new users;
- breakdowns: by command, by kind of resource (with each kind's commands), by user, by API key, by account (a
  superuser's), by HTTP status and by failure, and the resources that the commands acted on.

A user sees the commands of their own account only, unless they are a superuser, and only their own, unless they
administer the account (:func:`~smarter.apps.core.account.reports.scope.usage_scope`). Periods are in UTC, and a week
starts on Monday: :mod:`smarter.lib.reports.periods`. The report is not part of any scheduled distribution.
"""

from collections.abc import Iterable
from datetime import date, datetime, timedelta
from typing import Optional

from django.db.models import Count, Max, Min, Q, QuerySet

from smarter.apps.backoffice.api.web.cli.reports.contract import (
    MAX_ROWS,
    CliCommandCount,
    CliUsageAccount,
    CliUsageApiKey,
    CliUsageCommand,
    CliUsageFailure,
    CliUsageKind,
    CliUsagePeriod,
    CliUsageQuery,
    CliUsageReport,
    CliUsageResource,
    CliUsageStatus,
    CliUsageTotals,
    CliUsageUser,
)
from smarter.apps.core.account.models import Account, UserProfile
from smarter.apps.core.account.reports.charges import resolve_api_keys
from smarter.apps.core.account.reports.engine.resources import resolve_resources
from smarter.apps.core.account.reports.entries import (
    ERROR_STATUS,
    entries_of_api_key,
    entries_of_user,
    first_profiles,
    visible_entries,
)
from smarter.apps.core.account.reports.scope import usage_scope
from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.apps.core.journal.models import SAMJournal
from smarter.lib.reports.contract import UsageScope
from smarter.lib.reports.periods import (
    TRUNCATE,
    as_date,
    next_period_start,
    period_starts,
    range_bounds,
    report_range,
    today_utc,
)
from smarter.lib.typing import SmarterDictType

ANONYMOUS_USERNAME = "(anonymous)"
"""The username of the commands that no user sent."""

CLI_COMMANDS = (
    SmarterJournalCliCommands.APPLY.value,
    SmarterJournalCliCommands.DELETE.value,
    SmarterJournalCliCommands.DEPLOY.value,
    SmarterJournalCliCommands.DESCRIBE.value,
    SmarterJournalCliCommands.DOCUMENTS.value,
    SmarterJournalCliCommands.ENABLE_JOURNAL.value,
    SmarterJournalCliCommands.GET.value,
    SmarterJournalCliCommands.JSON_SCHEMA.value,
    SmarterJournalCliCommands.LOGS.value,
    SmarterJournalCliCommands.MANIFEST_EXAMPLE.value,
    SmarterJournalCliCommands.RESOURCES.value,
    SmarterJournalCliCommands.STATUS.value,
    SmarterJournalCliCommands.UNDEPLOY.value,
    SmarterJournalCliCommands.VALIDATE.value,
    SmarterJournalCliCommands.VERSION.value,
    SmarterJournalCliCommands.WHOAMI.value,
)
"""The cli's commands, besides ``prompt``, whose entries are the cli's whatever their thing."""

CHANGE_COMMANDS = (
    SmarterJournalCliCommands.APPLY.value,
    SmarterJournalCliCommands.DELETE.value,
    SmarterJournalCliCommands.DEPLOY.value,
    SmarterJournalCliCommands.UNDEPLOY.value,
)
"""The commands that change a resource."""


REQUESTS = Count("key")
"""The aggregate of a set of entries' commands."""

ERRORS = Count("key", filter=Q(status_code__gte=ERROR_STATUS))
"""The aggregate of a set of entries' failed commands."""


def cli_entries() -> QuerySet[SAMJournal]:
    """
    Return every journal entry of the cli's commands.

    They are the entries of :data:`CLI_COMMANDS`, and of the cli's ``prompt``, whose thing is ``Prompt``. An LLMClient's
    own ``prompt`` entries, and a Proxy's ``passthrough`` ones, are their resources' requests, which their own reports
    count. The journal doesn't record which client sent a command, so a web console page that sends one of these
    commands through the same api is counted too.

    :returns: The entries.
    """
    cli_prompt = Q(thing=SmarterJournalThings.PROMPT.value, command=SmarterJournalCliCommands.PROMPT.value)
    retval = SAMJournal.objects.filter(Q(command__in=CLI_COMMANDS) | cli_prompt)
    return retval


def filtered_entries(
    entries: QuerySet[SAMJournal],
    user: Optional[int],
    api_key: Optional[str],
    command: Optional[str],
    thing: Optional[str],
) -> QuerySet[SAMJournal]:
    """
    Only the entries that a query's filters keep.

    :param entries: The entries.
    :param user: A user's profile id, or None.
    :param api_key: A key id, ``none``, or None.
    :param command: A command's name, or None.
    :param thing: A kind of resource, or None.
    :returns: The entries.
    :raises UsageQueryError: if the key id is not a UUID.
    """
    retval = entries_of_user(entries, user)
    retval = entries_of_api_key(retval, api_key)
    if command:
        retval = retval.filter(command=command)
    if thing:
        retval = retval.filter(thing=thing)
    return retval


def distinct_sums() -> SmarterDictType:
    """
    Return the aggregates that a report computes over a set of entries, for ``QuerySet.aggregate()`` or ``annotate()``.

    They count the commands, those that failed, the different users and Smarter API keys that sent them, and the
    commands that no user sent.

    :returns: Django's aggregate expressions, by the name of the figure, e.g. ``requests``.
    """
    with_user = Q(user_id__isnull=False)
    with_key = ~Q(api_key_locator="")
    retval: SmarterDictType = {
        "requests": REQUESTS,
        "errors": ERRORS,
        "users": Count("user_id", distinct=True, filter=with_user),
        "api_keys": Count("api_key_locator", distinct=True, filter=with_key),
        "anonymous": Count("key", filter=Q(user_id__isnull=True)),
    }
    return retval


def accounts_of(user_ids: Iterable[object]) -> set[int]:
    """
    Return the accounts of some users.

    :param user_ids: The users' ids.
    :returns: Their accounts' ids.
    """
    retval: set[int] = set()
    for profile in first_profiles(user_ids).values():
        account_id = profile["account_id"]
        if account_id is not None:
            retval.add(account_id)
    return retval


def report_totals(entries: QuerySet[SAMJournal]) -> CliUsageTotals:
    """
    Return the totals of the report's entries.

    :param entries: The entries.
    :returns: The totals.
    """
    sums = entries.aggregate(**distinct_sums())
    user_ids = entries.exclude(user_id__isnull=True).values_list("user_id", flat=True).distinct()
    retval = CliUsageTotals(**sums, accounts=len(accounts_of(user_ids)))
    return retval


def commands_by_name(rows: Iterable[SmarterDictType]) -> list[CliCommandCount]:
    """
    Command counts, the most first.

    :param rows: Rows with ``command``, ``requests`` and ``errors``.
    :returns: One count per row.
    """
    retval: list[CliCommandCount] = []
    for row in rows:
        retval.append(CliCommandCount(command=row["command"], requests=row["requests"], errors=row["errors"]))
    retval.sort(key=lambda count: (-count.requests, count.command))
    return retval


def first_uses(entries: QuerySet[SAMJournal], user_ids: Iterable[object]) -> dict[object, datetime]:
    """
    When each of some users sent their first command, as far back as the journal goes.

    :param entries: Every entry that the user may see, over all time.
    :param user_ids: The users' ids.
    :returns: Each user's first command's time.
    """
    ids: list[int] = []
    for user_id in user_ids:
        if isinstance(user_id, int):
            ids.append(user_id)
    rows = entries.filter(user_id__in=ids).values("user_id").annotate(first=Min("created_at"))
    retval: dict[object, datetime] = {}
    for row in rows:
        retval[row["user_id"]] = row["first"]
    return retval


def new_users_by_period(
    starts: list[date], start: date, end: date, first_used: dict[object, datetime]
) -> dict[date, int]:
    """
    Return the users whose first command was in each period, and in the range.

    :param starts: The periods' first days, oldest first.
    :param start: The range's first day.
    :param end: The range's last day.
    :param first_used: Each user's first command, over all time.
    :returns: Each period's new users, by its first day.
    """
    retval: dict[date, int] = {}
    for first in first_used.values():
        day = as_date(first)
        if day < start or day > end:
            continue
        period = starts[0]
        for candidate in starts:
            if candidate <= day:
                period = candidate
        retval[period] = retval.get(period, 0) + 1
    return retval


def report_periods(
    query: CliUsageQuery,
    start: date,
    end: date,
    entries: QuerySet[SAMJournal],
    first_used: dict[object, datetime],
) -> list[CliUsagePeriod]:
    """
    One row per period, oldest first, with zeros for the periods without commands.

    :param query: The query, for its granularity.
    :param start: The range's first day.
    :param end: The range's last day.
    :param entries: The report's entries.
    :param first_used: Each of the entries' users' first command, over all time.
    :returns: The periods.
    :raises UsageQueryError: if the range has too many periods.
    """
    granularity = query.granularity
    starts = period_starts(granularity, start, end)
    truncate = TRUNCATE[granularity]
    by_period = entries.annotate(period=truncate("created_at"))
    sums: dict[date, SmarterDictType] = {}
    for row in by_period.values("period").annotate(**distinct_sums()):
        sums[as_date(row["period"])] = dict(row)
    commands: dict[date, list[SmarterDictType]] = {}
    for row in by_period.values("period", "command").annotate(requests=REQUESTS, errors=ERRORS):
        commands.setdefault(as_date(row["period"]), []).append(dict(row))
    users: dict[date, set[object]] = {}
    for row in by_period.exclude(user_id__isnull=True).values("period", "user_id").distinct():
        users.setdefault(as_date(row["period"]), set()).add(row["user_id"])
    new_users = new_users_by_period(starts, start, end, first_used)
    retval: list[CliUsagePeriod] = []
    for period_start in starts:
        period_sums: SmarterDictType = sums.get(period_start, {})
        day_after = next_period_start(granularity, period_start)
        period_end = min(end, day_after - timedelta(days=1))
        retval.append(
            CliUsagePeriod(
                start=period_start,
                end=period_end,
                requests=period_sums.get("requests", 0),
                errors=period_sums.get("errors", 0),
                users=period_sums.get("users", 0),
                api_keys=period_sums.get("api_keys", 0),
                anonymous=period_sums.get("anonymous", 0),
                accounts=len(accounts_of(users.get(period_start, set()))),
                new_users=new_users.get(period_start, 0),
                commands=commands_by_name(commands.get(period_start, [])),
            )
        )
    return retval


def report_commands(entries: QuerySet[SAMJournal]) -> list[CliUsageCommand]:
    """
    Return each command name's commands, the most first.

    :param entries: The entries.
    :returns: One row per command name.
    """
    with_user = Q(user_id__isnull=False)
    users = Count("user_id", distinct=True, filter=with_user)
    rows = (
        entries.values("command")
        .annotate(requests=REQUESTS, errors=ERRORS, users=users)
        .order_by("-requests", "command")
    )
    retval: list[CliUsageCommand] = []
    for row in rows:
        retval.append(CliUsageCommand(**row))
    return retval


def report_kinds(entries: QuerySet[SAMJournal]) -> list[CliUsageKind]:
    """
    Return each kind of resource's commands, the most first, with its commands by name.

    :param entries: The entries.
    :returns: One row per kind.
    """
    by_thing: dict[str, list[SmarterDictType]] = {}
    for row in entries.values("thing", "command").annotate(requests=REQUESTS, errors=ERRORS):
        by_thing.setdefault(row["thing"], []).append(dict(row))
    retval: list[CliUsageKind] = []
    for thing, rows in by_thing.items():
        requests = sum(row["requests"] for row in rows)
        errors = sum(row["errors"] for row in rows)
        retval.append(CliUsageKind(thing=thing, requests=requests, errors=errors, commands=commands_by_name(rows)))
    retval.sort(key=lambda kind: (-kind.requests, kind.thing))
    return retval


def report_users(entries: QuerySet[SAMJournal], first_used: dict[object, datetime]) -> list[CliUsageUser]:
    """
    Return each user's commands, the most first, at most :data:`MAX_ROWS`.

    :param entries: The entries.
    :param first_used: Each user's first command, over all time.
    :returns: One row per user; the anonymous commands are one row, with a null id.
    """
    rows = list(
        entries.values("user_id")
        .annotate(requests=REQUESTS, errors=ERRORS, last=Max("created_at"))
        .order_by("-requests")[:MAX_ROWS]
    )
    profiles = first_profiles(row["user_id"] for row in rows)
    retval: list[CliUsageUser] = []
    for row in rows:
        user_id = row["user_id"]
        profile = profiles.get(user_id)
        user_profile_id: Optional[int] = None
        username = ANONYMOUS_USERNAME
        if profile is not None:
            user_profile_id = profile["id"]
            username = profile["user__username"]
        retval.append(
            CliUsageUser(
                user_profile_id=user_profile_id,
                username=username,
                requests=row["requests"],
                errors=row["errors"],
                first_used_at=first_used.get(user_id),
                last_used_at=row["last"],
            )
        )
    return retval


def report_api_keys(entries: QuerySet[SAMJournal]) -> list[CliUsageApiKey]:
    """
    Return each Smarter API key's commands, the most first, at most :data:`MAX_ROWS`.

    :param entries: The entries.
    :returns: One row per key; the commands without a key are one row, with a null key id.
    """
    rows = list(
        entries.values("api_key_locator")
        .annotate(requests=REQUESTS, errors=ERRORS, last=Max("created_at"))
        .order_by("-requests")[:MAX_ROWS]
    )
    locators: list[Optional[str]] = []
    for row in rows:
        locators.append(row["api_key_locator"] or None)
    api_keys = resolve_api_keys(locators)
    retval: list[CliUsageApiKey] = []
    for row in rows:
        api_key = api_keys[row["api_key_locator"] or None]
        retval.append(
            CliUsageApiKey(
                key_id=api_key.key_id,
                name=api_key.name,
                requests=row["requests"],
                errors=row["errors"],
                last_used_at=row["last"],
            )
        )
    return retval


def report_accounts(entries: QuerySet[SAMJournal]) -> list[CliUsageAccount]:
    """
    Return each account's commands, the most first: the account of each command's user.

    :param entries: The entries.
    :returns: One row per account; the anonymous commands, and those of a user without an account, are one row, with a
        null id.
    """
    user_rows = entries.values("user_id").annotate(requests=REQUESTS, errors=ERRORS)
    profiles = first_profiles(row["user_id"] for row in user_rows)
    totals: dict[Optional[int], SmarterDictType] = {}
    for row in user_rows:
        profile = profiles.get(row["user_id"])
        account_id = profile["account_id"] if profile is not None else None
        account = totals.setdefault(account_id, {"requests": 0, "errors": 0, "users": 0})
        account["requests"] += row["requests"]
        account["errors"] += row["errors"]
        if row["user_id"] is not None:
            account["users"] += 1
    ids = [account_id for account_id in totals if account_id is not None]
    names: dict[int, SmarterDictType] = {}
    for account_row in Account.objects.filter(id__in=ids).values("id", "account_number", "company_name"):
        names[account_row["id"]] = dict(account_row)
    retval: list[CliUsageAccount] = []
    for account_id, account_totals in totals.items():
        found = names.get(account_id) if account_id is not None else None
        account_number = ""
        name = ""
        if found is not None:
            account_number = found["account_number"] or ""
            name = found["company_name"] or ""
        retval.append(
            CliUsageAccount(account_id=account_id, account_number=account_number, name=name, **account_totals)
        )
    retval.sort(key=lambda account: -account.requests)
    return retval


def report_statuses(entries: QuerySet[SAMJournal]) -> list[CliUsageStatus]:
    """
    Return the failed commands of each HTTP status, the most first.

    :param entries: The entries.
    :returns: One row per status.
    """
    failed = entries.filter(status_code__gte=ERROR_STATUS)
    rows = failed.values("status_code").annotate(requests=Count("key")).order_by("-requests", "status_code")
    retval: list[CliUsageStatus] = []
    for row in rows:
        retval.append(CliUsageStatus(status=row["status_code"], requests=row["requests"]))
    return retval


def report_failures(entries: QuerySet[SAMJournal]) -> list[CliUsageFailure]:
    """
    Return the failed commands of each kind, command and HTTP status, the most first, at most :data:`MAX_ROWS`.

    :param entries: The entries.
    :returns: One row per kind, command and status.
    """
    failed = entries.filter(status_code__gte=ERROR_STATUS)
    rows = (
        failed.values("thing", "command", "status_code")
        .annotate(requests=Count("key"))
        .order_by("-requests", "thing", "command")[:MAX_ROWS]
    )
    retval: list[CliUsageFailure] = []
    for row in rows:
        failure = CliUsageFailure(
            thing=row["thing"], command=row["command"], status=row["status_code"], requests=row["requests"]
        )
        retval.append(failure)
    return retval


def report_resources(entries: QuerySet[SAMJournal]) -> list[CliUsageResource]:
    """
    Return the resources that the commands acted on, the most used first, at most :data:`MAX_ROWS`.

    :param entries: The entries.
    :returns: One row per resource.
    """
    changes = Count("key", filter=Q(command__in=CHANGE_COMMANDS))
    rows = list(
        entries.exclude(resource_locator="")
        .values("resource_locator")
        .annotate(requests=REQUESTS, errors=ERRORS, changes=changes, last=Max("created_at"))
        .order_by("-requests", "resource_locator")[:MAX_ROWS]
    )
    resources = resolve_resources(row["resource_locator"] for row in rows)
    retval: list[CliUsageResource] = []
    for row in rows:
        locator = row["resource_locator"]
        resource = resources[locator]
        retval.append(
            CliUsageResource(
                kind=resource.kind,
                id=resource.resource_id,
                name=resource.name,
                record_locator=locator,
                requests=row["requests"],
                errors=row["errors"],
                changes=row["changes"],
                last_used_at=row["last"],
            )
        )
    return retval


def scoped_cli_entries(user_profile: UserProfile, scope: UsageScope) -> QuerySet[SAMJournal]:
    """
    Return the cli's entries that a user may see, over all time.

    :param user_profile: The user's profile.
    :param scope: The user's scope.
    :returns: The entries.
    """
    retval = visible_entries(cli_entries(), user_profile, scope)
    return retval


def build_usage_report(user_profile: UserProfile, query: CliUsageQuery) -> CliUsageReport:
    """
    Return the cli's usage report, as a user may see it.

    :param user_profile: The user's profile.
    :param query: The report's range, granularity and filters.
    :returns: The report.
    :raises UsageQueryError: if the range is invalid or has too many periods, or the key id is not a UUID.
    """
    scope = usage_scope(user_profile)
    start, end = report_range(query.granularity, query.start, query.end, today_utc())
    first_time, after_last_time = range_bounds(start, end)
    visible = scoped_cli_entries(user_profile, scope)
    filtered = filtered_entries(visible, query.user, query.api_key, query.command, query.thing)
    entries = filtered.filter(created_at__gte=first_time, created_at__lt=after_last_time)
    user_ids = entries.exclude(user_id__isnull=True).values_list("user_id", flat=True).distinct()
    first_used = first_uses(visible, user_ids)
    accounts: list[CliUsageAccount] = []
    if scope == "all":
        accounts = report_accounts(entries)
    retval = CliUsageReport(
        granularity=query.granularity,
        start=start,
        end=end,
        user=query.user,
        api_key=query.api_key,
        command=query.command,
        thing=query.thing,
        scope=scope,
        totals=report_totals(entries),
        periods=report_periods(query, start, end, entries, first_used),
        commands=report_commands(entries),
        kinds=report_kinds(entries),
        users=report_users(entries, first_used),
        api_keys=report_api_keys(entries),
        accounts=accounts,
        statuses=report_statuses(entries),
        failures=report_failures(entries),
        resources=report_resources(entries),
    )
    return retval


__all__ = [
    "ANONYMOUS_USERNAME",
    "CHANGE_COMMANDS",
    "CLI_COMMANDS",
    "build_usage_report",
    "cli_entries",
    "filtered_entries",
    "scoped_cli_entries",
]
