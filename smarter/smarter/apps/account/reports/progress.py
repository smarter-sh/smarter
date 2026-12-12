"""
The progress reports: what the students of a class have done.

- :func:`build_class_progress`: an account as a class, one row per student, those who haven't started first;
- :func:`build_student_progress`: one student's activity by day or week, their milestones, the requests of theirs that
  failed, and the resources that they own.

Nothing is recorded for the reports alone. What a student did is their journal entries
(:class:`~smarter.lib.journal.models.SAMJournal`), what they built is the resources that they own now, and what they
spent is their profile's charges. So:

- the journal is written only while the ``ENABLE_JOURNAL`` switch is on, and kept for
  ``SMARTER_PLATFORM_JOURNAL_RETENTION_MONTHS`` months: a range starts no earlier than :func:`earliest_day`;
- a request that no user signed in for, e.g. a prompt to a deployed LLMClient, is nobody's;
- an entry names a user, not an account: the requests of a user of several accounts are counted in each;
- a deleted LLMClient isn't counted.

Who sees whom is :func:`~smarter.lib.reports.scope.usage_scope`'s decision, as in the user list: a superuser sees every
account, an account's administrator their account, and anyone else only themselves. The reports have counts and times,
never what a student, or an LLM, wrote.
"""

from collections.abc import Iterable
from datetime import date, datetime, timedelta
from typing import Optional

from django.db.models import Count, Max, Min, Q, QuerySet
from django.db.models.functions import TruncDay
from django.utils import timezone

from smarter.apps.account.api.web.reports.contract import (
    INACTIVE_AFTER_DAYS,
    ClassProgressPeriod,
    ClassProgressQuery,
    ClassProgressReport,
    ClassProgressTotals,
    ProgressCounts,
    ProgressMilestone,
    ProgressStatus,
    StudentFailure,
    StudentMilestone,
    StudentProgress,
    StudentProgressPeriod,
    StudentProgressQuery,
    StudentProgressReport,
)
from smarter.apps.account.models import (
    Account,
    UserProfile,
    user_administers_account,
)
from smarter.apps.account.models.charge import Actuals, get_lifetime_actuals
from smarter.apps.account.reports.accounts import month_actuals
from smarter.apps.account.reports.users import (
    full_name,
    owned_resources,
    visible_accounts,
    visible_profiles,
)
from smarter.apps.account.utils.hierarchy import descendant_ids
from smarter.apps.llmclient.models import LLMClient
from smarter.lib.django.waffle import SmarterWaffleSwitches, switch_is_active
from smarter.lib.journal.enum import SmarterJournalCliCommands, SmarterJournalThings
from smarter.lib.journal.models import SAMJournal
from smarter.lib.journal.retention import retention_cutoff
from smarter.lib.reports.entries import ERROR_STATUS
from smarter.lib.reports.periods import (
    TRUNCATE,
    UsageQueryError,
    as_date,
    period_starts,
    range_bounds,
    report_range,
    today_utc,
)
from smarter.lib.reports.scope import usage_scope
from smarter.lib.typing import SmarterDictType

SERVER_ERROR_STATUS = 500
"""The lowest HTTP status of a failure of the platform, or of an LLM provider."""

LIMIT_STATUSES = (402, 429)
"""The HTTP statuses of a spent budget and of too many requests, which aren't a student's mistakes either."""

IS_PROMPT_COMMAND = Q(command=SmarterJournalCliCommands.PROMPT.value)
TO_LLMCLIENT = Q(thing=SmarterJournalThings.LLM_CLIENT.value)

IS_OWN_REQUEST = ~IS_PROMPT_COMMAND | TO_LLMCLIENT
"""The condition of the entries that are requests of their own.

A prompt that the cli sends is journaled twice, as the cli's and as the LLMClient's, and a guardrail's check of it once
more: only the LLMClient's counts.
"""

IS_PROMPT = (IS_PROMPT_COMMAND & TO_LLMCLIENT) | Q(command=SmarterJournalCliCommands.PASSTHROUGH.value)
"""The condition of the prompts: those sent to an LLMClient, and those sent to a Proxy."""

IS_APPLIED = Q(command=SmarterJournalCliCommands.APPLY.value, status_code__lt=ERROR_STATUS)
"""The condition of the manifests that were applied."""

IS_DEPLOYMENT = TO_LLMCLIENT & Q(command=SmarterJournalCliCommands.DEPLOY.value, status_code__lt=ERROR_STATUS)
"""The condition of an LLMClient's deployments.

The web console's aren't journaled.
"""

IS_FAILED = Q(status_code__gte=ERROR_STATUS)
IS_PLATFORM_ERROR = Q(status_code__gte=SERVER_ERROR_STATUS) | Q(status_code__in=LIMIT_STATUSES)
IS_REJECTED = IS_FAILED & ~IS_PLATFORM_ERROR

STATUS_ORDER: tuple[ProgressStatus, ...] = ("not_started", "unknown", "inactive", "active")
"""The order of a class's students: those who may need help first."""


###############################################################################
# What both reports share
###############################################################################
def earliest_day(today: date) -> date:
    """
    The first day whose journal entries are all kept.

    :param today: Today, in UTC.
    :returns: The day after the retention's cutoff.
    """
    cutoff = retention_cutoff()
    retval = min(as_date(cutoff) + timedelta(days=1), today)
    return retval


def progress_range(query: StudentProgressQuery, today: date) -> tuple[date, date]:
    """
    The range of days that a progress report covers.

    :param query: The report's query.
    :param today: Today, in UTC.
    :returns: The first and last days. A start before :func:`earliest_day` is moved to it.
    :raises UsageQueryError: if the range ends before it starts, or before the earliest day.
    """
    start, end = report_range(query.granularity, query.start, query.end, today)
    start = max(start, earliest_day(today))
    if end < start:
        raise UsageQueryError("The range ends before the journal's earliest day.")
    return start, end


def count_aggregates(within: Optional[Q] = None) -> SmarterDictType:
    """
    The aggregates of a set of entries: the database's part of :class:`ProgressCounts`.

    :param within: Counts only the entries that meet this too, or None for all.
    :returns: An aggregate for each of its fields.
    """
    own = IS_OWN_REQUEST
    if within is not None:
        own = own & within
    retval: SmarterDictType = {
        "requests": Count("key", filter=own),
        "prompts": Count("key", filter=own & IS_PROMPT),
        "manifests_applied": Count("key", filter=own & IS_APPLIED),
        "rejected": Count("key", filter=own & IS_REJECTED),
        "platform_errors": Count("key", filter=own & IS_PLATFORM_ERROR),
    }
    return retval


def counts_of(row: SmarterDictType) -> SmarterDictType:
    """
    The fields of :class:`ProgressCounts`, from a row of :func:`count_aggregates`.

    :param row: The row, which may have other columns too.
    :returns: The fields.
    """
    retval = {name: row[name] for name in ProgressCounts.model_fields}
    return retval


def entries_in_range(user_ids: Iterable[int], start: date, end: date) -> QuerySet[SAMJournal]:
    """
    The journal entries of some users in a range of days.

    :param user_ids: The users' ids.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The entries.
    """
    first_time, after_last_time = range_bounds(start, end)
    retval = SAMJournal.objects.filter(
        user_id__in=list(user_ids), created_at__gte=first_time, created_at__lt=after_last_time
    )
    return retval


def progress_status(
    last_active: Optional[datetime], has_worked: bool, journal_enabled: bool, now: datetime
) -> ProgressStatus:
    """
    Whether a student works.

    :param last_active: Their latest request, or None if the journal has none.
    :param has_worked: Whether they own an LLMClient or have spent anything, which they may have done while the
        journal was off, or longer ago than it is kept.
    :param journal_enabled: Whether the journal is being written.
    :param now: The time now.
    :returns: Their status.
    """
    if last_active is not None:
        inactive_before = now - timedelta(days=INACTIVE_AFTER_DAYS)
        if last_active >= inactive_before:
            return "active"
        return "inactive"
    if has_worked:
        return "inactive"
    if journal_enabled:
        return "not_started"
    return "unknown"


def journal_by_user(user_ids: list[int], start: date, end: date) -> dict[int, SmarterDictType]:
    """
    What the journal says of each of some users, in one query.

    :param user_ids: The users' ids.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: For each user with an entry, of any day, their :func:`count_aggregates` and ``days_active`` in the
        range, and their ``first_prompt`` and ``last_active`` of any day.
    """
    first_time, after_last_time = range_bounds(start, end)
    in_range = Q(created_at__gte=first_time, created_at__lt=after_last_time)
    rows = (
        SAMJournal.objects.filter(user_id__in=user_ids)
        .values("user_id")
        .annotate(
            first_prompt=Min("created_at", filter=IS_PROMPT),
            last_active=Max("created_at"),
            days_active=Count(TruncDay("created_at"), distinct=True, filter=in_range),
            **count_aggregates(in_range),
        )
        .order_by()
    )
    retval: dict[int, SmarterDictType] = {}
    for row in rows:
        retval[row["user_id"]] = dict(row)
    return retval


def llmclients_by_profile(profile_ids: list[int]) -> dict[int, tuple[int, int]]:
    """
    How many LLMClients each of some users owns.

    :param profile_ids: The users' profile ids.
    :returns: For each who owns one, how many, and how many of them are deployed.
    """
    rows = (
        LLMClient.objects.filter(user_profile_id__in=profile_ids)
        .values("user_profile_id")
        .annotate(owned=Count("id"), deployed_now=Count("id", filter=Q(deployed=True)))
        .order_by()
    )
    retval: dict[int, tuple[int, int]] = {}
    for row in rows:
        retval[row["user_profile_id"]] = (row["owned"], row["deployed_now"])
    return retval


def users_of_several_accounts(user_ids: list[int]) -> set[int]:
    """
    Which of some users have profiles in more than one account.

    :param user_ids: The users' ids.
    :returns: Their ids.
    """
    rows = UserProfile.objects.filter(user_id__in=user_ids).values("user_id")
    rows = rows.annotate(profiles=Count("id")).filter(profiles__gt=1).order_by()
    retval = {row["user_id"] for row in rows}
    return retval


def student_rows(profiles: list[UserProfile], start: date, end: date, journal_enabled: bool) -> list[StudentProgress]:
    """
    The progress of some students, in a fixed number of queries.

    :param profiles: Their profiles, with their users and accounts.
    :param start: The range's first day.
    :param end: The range's last day.
    :param journal_enabled: Whether the journal is being written.
    :returns: A row per profile, in the same order.
    """
    now = timezone.now()
    user_ids = [profile.user.pk for profile in profiles]
    profile_ids = [profile.pk for profile in profiles]
    locators = [profile.record_locator for profile in profiles]
    journal = journal_by_user(user_ids, start, end)
    llmclients = llmclients_by_profile(profile_ids)
    in_several = users_of_several_accounts(user_ids)
    lifetime = get_lifetime_actuals(locators)
    spent = month_actuals(locators, start, end)
    retval: list[StudentProgress] = []
    for profile in profiles:
        user = profile.user
        account = profile.account
        entries = journal.get(user.pk)
        counts: SmarterDictType = {}
        first_prompt: Optional[datetime] = None
        last_active: Optional[datetime] = None
        days_active = 0
        if entries is not None:
            counts = counts_of(entries)
            first_prompt = entries["first_prompt"]
            last_active = entries["last_active"]
            days_active = entries["days_active"]
        owned, deployed = llmclients.get(profile.pk, (0, 0))
        lifetime_actuals = lifetime[profile.record_locator]
        has_worked = owned > 0 or lifetime_actuals.records > 0
        range_actuals: Actuals = spent[profile.record_locator]
        row = StudentProgress(
            user_profile_id=profile.pk,
            username=user.username,
            full_name=full_name(user),
            email=user.email or "",
            account_id=account.pk,
            company_name=account.company_name or "",
            is_account_admin=user_administers_account(user, profile),
            in_other_accounts=user.pk in in_several,
            status=progress_status(last_active, has_worked, journal_enabled, now),
            date_joined=profile.created_at,
            last_login=user.last_login,
            first_prompt=first_prompt,
            last_active=last_active,
            days_active=days_active,
            llmclients=owned,
            llmclients_deployed=deployed,
            cost=float(range_actuals.total_cost),
            **counts,
        )
        retval.append(row)
    return retval


###############################################################################
# A class's progress
###############################################################################
def class_account(user_profile: UserProfile, account_id: Optional[int]) -> Optional[Account]:
    """
    The account of a class that a user may see.

    :param user_profile: The signed-in user's profile.
    :param account_id: The account's id, or None for the user's own.
    :returns: The account, or None if there is none that they may see. Anyone may see their own, where
        :func:`class_profiles` leaves a user who doesn't administer it only themselves.
    """
    if account_id is None:
        return user_profile.account
    accounts = visible_accounts(user_profile, usage_scope(user_profile))
    retval = accounts.filter(pk=account_id).first()
    return retval


def visible_descendants(user_profile: UserProfile, account: Account) -> list[int]:
    """
    The accounts under an account that a user may see: every one for a superuser, none for anyone else.

    :param user_profile: The signed-in user's profile.
    :param account: The account.
    :returns: The accounts' ids.
    """
    accounts = visible_accounts(user_profile, usage_scope(user_profile))
    under = accounts.filter(pk__in=descendant_ids(account.pk))
    retval = list(under.values_list("pk", flat=True))
    return retval


def class_profiles(
    user_profile: UserProfile, account_ids: list[int], include_administrators: bool
) -> list[UserProfile]:
    """
    The students of some accounts, as a user may see them.

    :param user_profile: The signed-in user's profile.
    :param account_ids: The accounts' ids.
    :param include_administrators: Whether to include the accounts' administrators.
    :returns: The profiles of the users who may sign in, without the unit tests' profiles, by username.
    """
    profiles = visible_profiles(user_profile, usage_scope(user_profile))
    profiles = profiles.filter(account_id__in=account_ids, user__is_active=True, is_test=False)
    profiles = profiles.select_related("user", "account").order_by("user__username", "pk")
    if include_administrators:
        return list(profiles)
    retval: list[UserProfile] = []
    for profile in profiles:
        if user_administers_account(profile.user, profile):
            continue
        retval.append(profile)
    return retval


def class_totals(profiles: list[UserProfile], students: list[StudentProgress]) -> ClassProgressTotals:
    """
    A class's students and their requests, added up, each student once.

    :param profiles: The students' profiles.
    :param students: Their rows, in the same order.
    :returns: The totals. What a user owns and spent differs by account, so it is added for each of their profiles.
    """
    retval = ClassProgressTotals()
    counted: set[int] = set()
    built: set[int] = set()
    deployed: set[int] = set()
    for profile, student in zip(profiles, students):
        user_id = profile.user.pk
        retval.llmclients += student.llmclients
        retval.llmclients_deployed += student.llmclients_deployed
        retval.cost += student.cost
        if student.llmclients > 0:
            built.add(user_id)
        if student.llmclients_deployed > 0:
            deployed.add(user_id)
        if user_id in counted:
            continue
        counted.add(user_id)
        retval.students += 1
        if student.first_prompt is not None:
            retval.prompted += 1
        for name in ProgressCounts.model_fields:
            total = getattr(retval, name) + getattr(student, name)
            setattr(retval, name, total)
    retval.built = len(built)
    retval.deployed = len(deployed)
    for user_status in user_statuses(profiles, students).values():
        setattr(retval, user_status, getattr(retval, user_status) + 1)
    return retval


def user_statuses(profiles: list[UserProfile], students: list[StudentProgress]) -> dict[int, ProgressStatus]:
    """
    Each user's status, the furthest of their rows': a user who built something in one account has started.

    :param profiles: The students' profiles.
    :param students: Their rows, in the same order.
    :returns: Each user's status, by id.
    """
    retval: dict[int, ProgressStatus] = {}
    for profile, student in zip(profiles, students):
        user_id = profile.user.pk
        known = retval.get(user_id)
        if known is None or STATUS_ORDER.index(student.status) > STATUS_ORDER.index(known):
            retval[user_id] = student.status
    return retval


def class_periods(
    entries: QuerySet[SAMJournal], query: StudentProgressQuery, start: date, end: date
) -> list[ClassProgressPeriod]:
    """
    A class's requests in each period of a range.

    :param entries: The range's entries.
    :param query: The report's query.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: Every period, oldest first, those without requests too.
    """
    by_start: dict[date, ClassProgressPeriod] = {}
    for first_day in period_starts(query.granularity, start, end):
        by_start[first_day] = ClassProgressPeriod(start=first_day)
    for row in period_rows(entries, query):
        first_day = as_date(row["period"])
        by_start[first_day] = ClassProgressPeriod(start=first_day, active_students=row["users"], **counts_of(row))
    return list(by_start.values())


def period_rows(entries: QuerySet[SAMJournal], query: StudentProgressQuery) -> list[SmarterDictType]:
    """
    The counts of the periods that have entries.

    :param entries: The entries.
    :param query: The report's query, whose granularity is the periods' length.
    :returns: A row per period, with its start (``period``), its ``users`` and its :func:`count_aggregates`.
    """
    truncate = TRUNCATE[query.granularity]
    by_period = entries.annotate(period=truncate("created_at")).values("period")
    rows = by_period.annotate(users=Count("user_id", distinct=True), **count_aggregates())
    retval: list[SmarterDictType] = [dict(row) for row in rows.order_by("period")]
    return retval


def student_order(student: StudentProgress) -> tuple[int, str]:
    """The sort key of a class's students: by status, in :data:`STATUS_ORDER`, then by username."""
    retval = (STATUS_ORDER.index(student.status), student.username)
    return retval


def build_class_progress(user_profile: UserProfile, account: Account, query: ClassProgressQuery) -> ClassProgressReport:
    """
    A class's progress: one row per student.

    :param user_profile: The signed-in user's profile.
    :param account: The class's account, one that :func:`class_account` found.
    :param query: The report's query.
    :returns: The report.
    :raises UsageQueryError: if the range can't be reported.
    """
    today = today_utc()
    start, end = progress_range(query, today)
    descendants = visible_descendants(user_profile, account)
    account_ids = [account.pk]
    if query.include_children:
        account_ids += descendants
    profiles = class_profiles(user_profile, account_ids, query.include_administrators)
    journal_enabled = switch_is_active(SmarterWaffleSwitches.ENABLE_JOURNAL)
    students = student_rows(profiles, start, end, journal_enabled)
    user_ids = {profile.user.pk for profile in profiles}
    entries = entries_in_range(user_ids, start, end)
    retval = ClassProgressReport(
        scope=usage_scope(user_profile),
        account_id=account.pk,
        account_number=account.account_number or "",
        company_name=account.company_name or "",
        child_accounts=len(descendants),
        include_children=query.include_children,
        include_administrators=query.include_administrators,
        granularity=query.granularity,
        start=start,
        end=end,
        earliest=earliest_day(today),
        journal_enabled=journal_enabled,
        inactive_after_days=INACTIVE_AFTER_DAYS,
        totals=class_totals(profiles, students),
        periods=class_periods(entries, query, start, end),
        students=sorted(students, key=student_order),
    )
    return retval


###############################################################################
# A student's progress
###############################################################################
def student_periods(
    entries: QuerySet[SAMJournal], query: StudentProgressQuery, start: date, end: date
) -> list[StudentProgressPeriod]:
    """
    A student's requests in each period of a range.

    :param entries: The range's entries.
    :param query: The report's query.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: Every period, oldest first, those without requests too.
    """
    by_start: dict[date, StudentProgressPeriod] = {}
    for first_day in period_starts(query.granularity, start, end):
        by_start[first_day] = StudentProgressPeriod(start=first_day)
    for row in period_rows(entries, query):
        first_day = as_date(row["period"])
        by_start[first_day] = StudentProgressPeriod(start=first_day, **counts_of(row))
    return list(by_start.values())


def student_failures(entries: QuerySet[SAMJournal]) -> list[StudentFailure]:
    """
    A student's failed requests, by kind of resource, command and HTTP status.

    :param entries: The range's entries.
    :returns: The failures, the most first. They add up to the rejected requests and the platform's errors.
    """
    failed = entries.filter(IS_OWN_REQUEST & IS_FAILED)
    rows = failed.values("thing", "command", "status_code").annotate(requests=Count("key"))
    retval: list[StudentFailure] = []
    for row in rows.order_by("-requests", "thing", "command", "status_code"):
        retval.append(StudentFailure(**row))
    return retval


def milestone(name: ProgressMilestone, reached_at: Optional[datetime], reached: bool = False) -> StudentMilestone:
    """
    A milestone.

    :param name: Which one.
    :param reached_at: When it was reached, or None if that isn't known.
    :param reached: Whether it was reached, when its time isn't known.
    :returns: The milestone, reached if it has a time.
    """
    retval = StudentMilestone(milestone=name, reached=reached or reached_at is not None, reached_at=reached_at)
    return retval


def student_milestones(profile: UserProfile, student: StudentProgress) -> list[StudentMilestone]:
    """
    What a student has reached, in the order of a course.

    :param profile: The student's profile.
    :param student: Their row.
    :returns: Every milestone, those that they haven't reached too. The first LLMClient is the oldest that they own
        now; the first deployment has a time only if it was journaled.
    """
    entries = SAMJournal.objects.filter(user_id=profile.user.pk)
    firsts = entries.aggregate(
        request=Min("created_at"),
        manifest=Min("created_at", filter=IS_APPLIED),
        deployment=Min("created_at", filter=IS_DEPLOYMENT),
    )
    owned = LLMClient.objects.filter(user_profile_id=profile.pk).aggregate(first=Min("created_at"))
    retval = [
        milestone("joined", profile.created_at),
        milestone("first_request", firsts["request"]),
        milestone("first_manifest", firsts["manifest"]),
        milestone("first_prompt", student.first_prompt),
        milestone("first_llmclient", owned["first"]),
        milestone("first_deployment", firsts["deployment"], reached=student.llmclients_deployed > 0),
    ]
    return retval


def build_student_progress(
    user_profile: UserProfile, profile: UserProfile, query: StudentProgressQuery
) -> StudentProgressReport:
    """
    One student's progress.

    :param user_profile: The signed-in user's profile.
    :param profile: The student's profile, one that :func:`~smarter.apps.account.reports.users.detail_profile` found.
    :param query: The report's query.
    :returns: The report.
    :raises UsageQueryError: if the range can't be reported.
    """
    today = today_utc()
    start, end = progress_range(query, today)
    journal_enabled = switch_is_active(SmarterWaffleSwitches.ENABLE_JOURNAL)
    student = student_rows([profile], start, end, journal_enabled)[0]
    entries = entries_in_range([profile.user.pk], start, end)
    retval = StudentProgressReport(
        scope=usage_scope(user_profile),
        student=student,
        granularity=query.granularity,
        start=start,
        end=end,
        earliest=earliest_day(today),
        journal_enabled=journal_enabled,
        inactive_after_days=INACTIVE_AFTER_DAYS,
        milestones=student_milestones(profile, student),
        periods=student_periods(entries, query, start, end),
        failures=student_failures(entries),
        resources=owned_resources(profile),
    )
    return retval


__all__ = [
    "build_class_progress",
    "build_student_progress",
    "class_account",
    "class_periods",
    "class_profiles",
    "class_totals",
    "earliest_day",
    "journal_by_user",
    "llmclients_by_profile",
    "milestone",
    "progress_range",
    "progress_status",
    "student_failures",
    "student_milestones",
    "student_periods",
    "student_rows",
    "users_of_several_accounts",
    "visible_descendants",
]
