"""
The contract of the account reports: the JSON of their api, as Pydantic models.

The web console's Reports page reports on an organization's people from these:

- the user list (:class:`AccountUsersReport`): every user that the signed-in user may see, banded by account, with
  when each last signed in, whether they are active, and what they have spent over their lifetime;
- the account choices (:class:`AccountChoices`): the accounts whose company name contains some text, for the user
  list's Account filter to suggest as the user types;
- a user's detail (:class:`UserDetailReport`): one user, their usage by month, and the resources that they own;
- the account summary (:class:`AccountSummaryReport`): one row per account, with when it was created, when it was
  last active, its users, and its requests, tokens and cost in one month;
- an account's detail (:class:`AccountDetailReport`): one account, its attributes, its users, how many of each kind of
  resource it has, its recent activity, and its usage by month;
- a class's progress (:class:`ClassProgressReport`): an account as a class, with one row per student: whether they
  have started, when they were last active, and what they did;
- a student's progress (:class:`StudentProgressReport`): one student's activity by day or week, their milestones, the
  requests of theirs that failed, and the resources that they own;
- the budget history (:class:`BudgetHistoryReport`): one row per resource that has a budget, with its spending in each
  of the last billing periods, and which of them reached the limit;
- the credentials (:class:`CredentialsReport`): every Secret and Smarter API key, with when each was last used and
  when it expires, never its value;
- the latency (:class:`LatencyReport`): how long the requests of a range took, by period, resource, command and LLM, and
  the slowest of them;
- the errors (:class:`ErrorsReport`): the requests of a range that failed, by period, command, user and account, with
  the share of all requests that they are, and those requests one by one (:class:`FailedRequestsPage`).

A user's usage is their profile's charges: every LLM call that they made, from any LLMClient, Proxy or guardrail,
whether aggregated or not, the same figures as their budgets read. Its api, :mod:`smarter.apps.backoffice.dashboard.api.web.reports.views`,
builds every response from these models. The JSON is camelCase.

``manage.py export_account_reports_schema`` writes the models' JSON Schema to ``account-reports.schema.json``, beside
this module, from which the web console generates its TypeScript types (``make account-reports-contract``). A test
fails if the committed schema is out of date.

It imports nothing of Django, so that the schema can be generated from it alone.
"""

from datetime import date, datetime
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field
from pydantic.json_schema import models_json_schema

from smarter.lib import json
from smarter.lib.json_schema import smarter_schema_id
from smarter.lib.reports.contract import Granularity, UsageReportModel, UsageScope
from smarter.lib.typing import SmarterDictType

SCHEMA_PATH = Path(__file__).parent / "account-reports.schema.json"
"""The committed JSON Schema of the contract."""
SCHEMA_ID = smarter_schema_id("account-reports.schema.json")

MAX_FILTER_LENGTH = 255
"""The longest text that a filter may have: the length of an account's company name."""

MAX_ACCOUNT_CHOICES = 20
"""The most accounts that the Account filter suggests at once."""

MONTH_PATTERN = r"^[0-9]{4}-(0[1-9]|1[0-2])$"
"""A month, as the account summary's query names it: YYYY-MM."""


class UserUsageTotals(UsageReportModel):
    """What a set of LLM calls adds up to."""

    requests: int = Field(default=0, description="The LLM calls.")
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost: float = Field(default=0.0, description="The cost of the tokens, in USD, at Smarter's LLM prices.")


class AccountUser(UserUsageTotals):
    """One user of an account, with their lifetime usage in it."""

    user_profile_id: int = Field(..., description="The user's profile id in the account, for the user's detail.")
    username: str
    full_name: str = Field(..., description="The user's first and last names, or empty.")
    email: str
    is_active: bool = Field(..., description="Whether the user may sign in.")
    is_account_admin: bool = Field(..., description="Whether the user administers the account.")
    date_joined: datetime = Field(..., description="When the user joined the account.")
    last_login: Optional[datetime] = Field(..., description="When the user last signed in, or null if never.")


class AccountUsersBand(UsageReportModel):
    """One account's band of the user list: its users, and their subtotals (``totals``), their lifetime usage added up."""

    account_id: int
    account_number: str
    company_name: str
    is_active: bool = Field(..., description="Whether the account is active.")
    totals: UserUsageTotals
    users: list[AccountUser] = Field(..., description="Its users, by username.")


class AccountUsersReport(UsageReportModel):
    """The user list: every user that the signed-in user may see, banded by account, and every band's ``totals``."""

    scope: UsageScope
    account: Optional[str] = Field(
        ..., description="The Account filter: only the accounts whose company name contains it, or null for all."
    )
    users: int = Field(..., description="The users of every band.")
    totals: UserUsageTotals
    accounts: list[AccountUsersBand] = Field(..., description="The bands, by company name.")


class AccountUsersQuery(UsageReportModel):
    """The query string of the user list."""

    account: Optional[str] = Field(
        default=None,
        max_length=MAX_FILTER_LENGTH,
        description="Only the accounts whose company name contains this, ignoring case.",
    )


class AccountChoice(UsageReportModel):
    """An account that the Account filter suggests."""

    account_id: int
    account_number: str
    company_name: str


class AccountChoices(UsageReportModel):
    """The accounts that the Account filter suggests for some text."""

    query: str = Field(..., description="The text that the user typed.")
    accounts: list[AccountChoice] = Field(
        ..., description=f"The accounts that contain it, by company name, at most {MAX_ACCOUNT_CHOICES}."
    )


class AccountChoicesQuery(UsageReportModel):
    """The query string of the account choices."""

    q: str = Field(
        default="",
        max_length=MAX_FILTER_LENGTH,
        description="The text that the user typed: the start of, or any part of, a company name.",
    )


class UserUsageMonth(UserUsageTotals):
    """A user's usage in one month."""

    start: date = Field(..., description="The month's first day.")
    end: date = Field(..., description="The month's last day.")


class OwnedResource(UserUsageTotals):
    """
    A resource that the user owns, with its own lifetime usage.

    A resource's usage is every call that used it, whoever made it, so the resources don't add up to the user's.
    """

    kind: str = Field(..., description="The resource's model, e.g. LLMClient, Secret or SmarterAuthToken.")
    resource_id: Optional[int] = Field(
        ..., description="The resource's id, or null for one whose id isn't a number, e.g. a Smarter API key."
    )
    name: str
    created_at: datetime
    updated_at: datetime


class UserDetailReport(UsageReportModel):
    """
    One user: who they are, their usage by month, and the resources that they own.

    ``lifetime`` is their usage since they joined the account, and ``totals`` the months' usage, added up.
    """

    scope: UsageScope
    user_profile_id: int
    username: str
    full_name: str = Field(..., description="The user's first and last names, or empty.")
    email: str
    is_active: bool = Field(..., description="Whether the user may sign in.")
    is_account_admin: bool = Field(..., description="Whether the user administers the account.")
    date_joined: datetime = Field(..., description="When the user joined the account.")
    last_login: Optional[datetime] = Field(..., description="When the user last signed in, or null if never.")
    account_id: int
    account_number: str
    company_name: str
    start: date = Field(..., description="The first day of the report's first month.")
    end: date = Field(..., description="The report's last day.")
    lifetime: UserUsageTotals
    totals: UserUsageTotals
    months: list[UserUsageMonth] = Field(..., description="The usage of each month of the range, oldest first.")
    resources: list[OwnedResource] = Field(..., description="The resources that the user owns, by kind and name.")


class UserDetailQuery(UsageReportModel):
    """The query string of a user's detail."""

    start: Optional[date] = Field(
        default=None, description="The range's first day, or null for the last 12 months. Its month is reported whole."
    )
    end: Optional[date] = Field(default=None, description="The range's last day, or null for today.")


class AccountSummaryRow(UserUsageTotals):
    """
    One account of the summary, with its usage in the month: the calls charged to the account, from any of its users.

    ``lastActivity`` is the later of the account's last LLM call, at any time, and its users' last sign-in.
    """

    account_id: int
    account_number: str
    company_name: str
    is_active: bool = Field(..., description="Whether the account is active.")
    created_at: datetime = Field(..., description="When the account was created.")
    last_activity: Optional[datetime] = Field(
        ..., description="The later of its last LLM call and its users' last sign-in, or null if it has neither."
    )
    users: int = Field(..., description="Its users.")


class AccountSummaryReport(UsageReportModel):
    """The account summary: one row per account that the signed-in user may see, with its usage in one month."""

    scope: UsageScope
    month: str = Field(..., description="The month, YYYY-MM.")
    start: date = Field(..., description="The month's first day.")
    end: date = Field(..., description="The month's last day.")
    account: Optional[str] = Field(
        ..., description="The Account filter: only the accounts whose company name contains it, or null for all."
    )
    users: int = Field(..., description="The users of every row.")
    totals: UserUsageTotals
    accounts: list[AccountSummaryRow] = Field(..., description="The accounts, by company name.")


class AccountSummaryQuery(UsageReportModel):
    """The query string of the account summary."""

    month: Optional[str] = Field(
        default=None, pattern=MONTH_PATTERN, description="The month, YYYY-MM, or null for this month, in UTC."
    )
    account: Optional[str] = Field(
        default=None,
        max_length=MAX_FILTER_LENGTH,
        description="Only the accounts whose company name contains this, ignoring case.",
    )


class ResourceCount(UsageReportModel):
    """How many resources of one kind an account's users own."""

    kind: str = Field(..., description="The resources' model, e.g. LLMClient, Secret or SmarterAuthToken.")
    count: int


class AccountActivity(UsageReportModel):
    """One journaled command that one of the account's users ran, as the dashboard's Recent Activity lists it."""

    created_at: Optional[datetime] = Field(..., description="When the command ran.")
    username: Optional[str] = Field(..., description="Who ran it, or null if anonymous.")
    thing: str = Field(..., description="The kind of resource that it ran on, e.g. Plugin.")
    command: str = Field(..., description="The command, e.g. apply or prompt.")
    status_code: int = Field(..., description="The http status of its response.")
    total_tokens: Optional[int] = Field(
        ..., description="The tokens that it used, for a prompt or a passthrough that reported them, or null."
    )


class AccountDetailReport(UsageReportModel):
    """
    One account: its attributes, its users, its resources, its recent activity and its usage by month.

    An account's usage is the calls charged to it, from any of its users. ``lifetime`` is its usage since it was
    created, and ``totals`` the months' usage, added up. ``lastActivity`` is the later of its last LLM call and its
    users' last sign-in. ``activity`` is empty while the journal isn't written: see ``journalEnabled``.
    """

    scope: UsageScope
    account_id: int
    account_number: str
    company_name: str
    is_active: bool = Field(..., description="Whether the account is active.")
    is_default_account: bool = Field(..., description="Whether it is the organization's default account.")
    parent: Optional[str] = Field(..., description="The company name of the account above it, or null.")
    phone_number: str
    address1: str
    address2: str
    city: str
    state: str
    postal_code: str
    country: str
    language: str
    timezone: str
    currency: str
    created_at: datetime = Field(..., description="When the account was created.")
    updated_at: datetime = Field(..., description="When the account was last changed.")
    users: int = Field(..., description="Its users.")
    last_login: Optional[datetime] = Field(..., description="When one of its users last signed in, or null if never.")
    last_activity: Optional[datetime] = Field(
        ..., description="The later of its last LLM call and its users' last sign-in, or null if it has neither."
    )
    pending_deployments: int = Field(..., description="Its LLMClients that aren't deployed.")
    resources: list[ResourceCount] = Field(..., description="How many of each kind of resource it has, by kind.")
    journal_enabled: bool = Field(..., description="Whether the journal is being written.")
    activity: list[AccountActivity] = Field(..., description="Its users' latest journaled commands, newest first.")
    start: date = Field(..., description="The first day of the report's first month.")
    end: date = Field(..., description="The report's last day.")
    lifetime: UserUsageTotals
    totals: UserUsageTotals
    months: list[UserUsageMonth] = Field(..., description="The usage of each month of the range, oldest first.")


class AccountDetailQuery(UserDetailQuery):
    """The query string of an account's detail: its range, as a user's detail has."""


###############################################################################
# Class progress
###############################################################################
ProgressGranularity = Literal["day", "week"]
"""The length of a progress report's periods."""

ProgressStatus = Literal["not_started", "active", "inactive", "unknown"]
"""Whether a student works.

``active`` and ``inactive`` students have done something, the active ones in the last :data:`INACTIVE_AFTER_DAYS` days.
A ``not_started`` student has done nothing, though they may have signed in. ``unknown`` is a student of whom nothing is
recorded while the journal isn't written, so that they aren't reported as not started.
"""

ProgressMilestone = Literal[
    "joined", "first_request", "first_manifest", "first_prompt", "first_llmclient", "first_deployment"
]
"""What a student reaches, in the order of a course."""

INACTIVE_AFTER_DAYS = 7
"""How many days without a request make a student inactive."""


class ProgressCounts(UsageReportModel):
    """
    What a set of a student's, or a class's, requests adds up to, from the journal.

    ``requests`` is every request, so it includes the prompts, the manifests applied, and the failures: the
    ``rejected`` and the ``platformErrors``.
    """

    requests: int = 0
    prompts: int = Field(default=0, description="The prompts sent to an LLMClient or a Proxy, those that failed too.")
    manifests_applied: int = Field(default=0, description="The manifests that were applied successfully.")
    rejected: int = Field(
        default=0,
        description="The requests refused for what they asked: an HTTP status of 400 to 499, but 402 and 429.",
    )
    platform_errors: int = Field(
        default=0,
        description="The failures that aren't the student's: an HTTP status of 500 or more, 402 (a budget) or 429.",
    )


class StudentProgress(ProgressCounts):
    """One student of a class.

    The counts, ``daysActive`` and ``cost`` are the range's; the rest is of any day.
    """

    user_profile_id: int = Field(..., description="The student's profile id in the account, for their progress.")
    username: str
    full_name: str = Field(..., description="The student's first and last names, or empty.")
    email: str
    account_id: int
    company_name: str = Field(..., description="The account's company name.")
    is_account_admin: bool = Field(..., description="Whether the user administers the account.")
    in_other_accounts: bool = Field(
        ...,
        description="Whether the user has profiles in other accounts. The journal records the user, so their requests "
        "in every account are counted in each.",
    )
    status: ProgressStatus
    date_joined: datetime = Field(..., description="When the user joined the account.")
    last_login: Optional[datetime] = Field(..., description="When the user last signed in, or null if never.")
    first_prompt: Optional[datetime] = Field(..., description="Their first prompt in the journal, or null.")
    last_active: Optional[datetime] = Field(..., description="Their latest request in the journal, or null.")
    days_active: int = Field(..., description="The days of the range, in UTC, with a request.")
    llmclients: int = Field(..., description="The LLMClients that they own now.")
    llmclients_deployed: int = Field(..., description="Those that are deployed now.")
    cost: float = Field(..., description="The cost of their LLM calls in the account, in USD.")


class ClassProgressTotals(ProgressCounts):
    """
    A class's students, and their requests, added up.

    A student who is in two of the report's accounts counts once here, though they have a row in each.
    """

    students: int = 0
    not_started: int = 0
    active: int = 0
    inactive: int = 0
    unknown: int = 0
    prompted: int = Field(default=0, description="The students who have ever sent a prompt.")
    built: int = Field(default=0, description="The students who own an LLMClient.")
    deployed: int = Field(default=0, description="The students who own a deployed LLMClient.")
    llmclients: int = 0
    llmclients_deployed: int = 0
    cost: float = 0.0


class ClassProgressPeriod(ProgressCounts):
    """One day's or week's requests of a class."""

    start: date = Field(..., description="The period's first day. A week starts on Monday.")
    active_students: int = Field(default=0, description="The students with a request in it.")


class ClassProgressReport(UsageReportModel):
    """
    An account as a class: one row per student, those who haven't started first.

    ``journalEnabled`` says whether requests are being recorded. While they aren't, nothing new is counted.
    """

    scope: UsageScope
    account_id: int
    account_number: str
    company_name: str
    child_accounts: int = Field(
        ..., description="The accounts under it, at any depth, that the signed-in user may see."
    )
    include_children: bool = Field(..., description="Whether the students of those accounts are included.")
    include_administrators: bool = Field(..., description="Whether the accounts' administrators are included.")
    granularity: ProgressGranularity
    start: date
    end: date
    earliest: date = Field(..., description="The first day that a range may have: older requests are deleted.")
    journal_enabled: bool = Field(..., description="Whether the journal is being written.")
    inactive_after_days: int = Field(..., description="How many days without a request make a student inactive.")
    totals: ClassProgressTotals
    periods: list[ClassProgressPeriod] = Field(..., description="Every period of the range, oldest first.")
    students: list[StudentProgress] = Field(
        ..., description="The students: not started, unknown, inactive, then active, each by username."
    )


class StudentProgressPeriod(ProgressCounts):
    """One day's or week's requests of a student."""

    start: date = Field(..., description="The period's first day. A week starts on Monday.")


class StudentMilestone(UsageReportModel):
    """
    One of a student's milestones.

    It may be reached without a known time, e.g. a deployment from the web console, which isn't journaled.
    """

    milestone: ProgressMilestone
    reached: bool
    reached_at: Optional[datetime]


class StudentFailure(UsageReportModel):
    """A student's failed requests of one kind of resource, command and HTTP status."""

    thing: str = Field(..., description="The kind of resource, e.g. LLMClient.")
    command: str = Field(..., description="The command, e.g. apply or prompt.")
    status_code: int
    requests: int


class StudentProgressReport(UsageReportModel):
    """One student's progress: never what they, or an LLM, wrote."""

    scope: UsageScope
    student: StudentProgress
    granularity: ProgressGranularity
    start: date
    end: date
    earliest: date = Field(..., description="The first day that a range may have: older requests are deleted.")
    journal_enabled: bool = Field(..., description="Whether the journal is being written.")
    inactive_after_days: int = Field(..., description="How many days without a request make a student inactive.")
    milestones: list[StudentMilestone]
    periods: list[StudentProgressPeriod] = Field(..., description="Every period of the range, oldest first.")
    failures: list[StudentFailure] = Field(..., description="The range's failed requests, the most first.")
    resources: list[OwnedResource] = Field(..., description="The resources that the student owns, by kind and name.")


class StudentProgressQuery(UsageReportModel):
    """The query string of a student's progress."""

    granularity: ProgressGranularity = "day"
    start: Optional[date] = Field(default=None, description="The first day. 30 days, or 12 weeks, by default.")
    end: Optional[date] = Field(default=None, description="The last day. Today, in UTC, by default.")


class ClassProgressQuery(StudentProgressQuery):
    """The query string of a class's progress."""

    account: Optional[int] = Field(
        default=None, description="The class's account, by id, or null for the signed-in user's own."
    )
    include_children: bool = Field(default=False, description="Whether to include the accounts under it.")
    include_administrators: bool = Field(default=False, description="Whether to include the administrators.")


BudgetPeriodName = Literal["hour", "day", "week", "month"]
"""A budget's billing period."""

BudgetUnitName = Literal["cost", "tokens"]
"""What a budget's limits measure: the cost, in USD, or the total tokens."""

BudgetActionName = Literal["block", "warn"]
"""What happens when a budget's limit is reached."""

BUDGET_HISTORY_PERIODS = 12
"""The most billing periods that a budget's history has, the current one included."""


class BudgetHistoryPeriod(UsageReportModel):
    """A resource's spending in one billing period, beside the budget's periodic limit as it is now."""

    start: datetime = Field(..., description="The period's beginning. A week starts on Monday.")
    actual: float = Field(..., description="The spending, in the budget's unit, from when the budget was attached.")
    percent: Optional[float] = Field(..., description="The spending's share of the periodic limit, or null for none.")
    is_over: bool = Field(..., description="Whether the spending reached the periodic limit.")


class BudgetHistoryRow(UsageReportModel):
    """A budget that is attached to a resource, and the resource's spending against it."""

    constraint_id: int = Field(..., description="The id of the budget's attachment to the resource.")
    budget_id: int
    budget_name: str
    resource_kind: str = Field(..., description="The kind of resource, e.g. UserProfile, Account or LLMClient.")
    resource_name: str = Field(..., description="Its name, e.g. a user's username, or empty for a deleted one.")
    period: BudgetPeriodName
    unit: BudgetUnitName
    action: BudgetActionName
    start_date: datetime = Field(..., description="When the budget began to apply to the resource.")
    expires_at: Optional[datetime] = Field(..., description="When it stops applying, or null for never.")
    is_active: bool = Field(..., description="Whether the budget is enforced on the resource.")
    is_expired: bool = Field(..., description="Whether its duration has ended.")
    is_locked: bool = Field(..., description="Whether it blocks charges to the resource now.")
    periodic_limit: Optional[float] = Field(..., description="The limit of a billing period, or null for none.")
    periodic_actual: float = Field(..., description="The spending in the current billing period.")
    periodic_percent: Optional[float]
    absolute_limit: Optional[float] = Field(..., description="The limit of all the spending, or null for none.")
    absolute_actual: Optional[float] = Field(
        ..., description="All the spending since the budget was attached, or null without an absolute limit."
    )
    absolute_percent: Optional[float]
    is_over: bool = Field(..., description="Whether the spending has reached either limit now.")
    warned_at: Optional[datetime] = Field(..., description="When its warning was last sent.")
    exceeded_at: Optional[datetime] = Field(..., description="When a limit was last reached.")
    periods_over: int = Field(..., description="How many of ``periods`` reached the periodic limit.")
    periods: list[BudgetHistoryPeriod] = Field(
        ...,
        description=(
            f"The last {BUDGET_HISTORY_PERIODS} billing periods, oldest first: fewer for a budget that was attached "
            "later. An hourly budget's are this month's, because older usage is kept by day."
        ),
    )


class BudgetHistoryTotals(UsageReportModel):
    """The rows of a budget history, counted."""

    attached: int = Field(default=0, description="The resources with a budget: the rows.")
    over_now: int = Field(default=0, description="Those whose spending has reached a limit now.")
    locked: int = Field(default=0, description="Those that a budget blocks now.")
    with_overruns: int = Field(default=0, description="Those with a period that reached its limit.")


class BudgetHistoryReport(UsageReportModel):
    """Every budget that is attached to a resource that the signed-in user may see, the most overrun first."""

    scope: UsageScope
    totals: BudgetHistoryTotals
    budgets: list[BudgetHistoryRow]


CredentialKind = Literal["secret", "apikey"]
"""The kinds of credential: a Secret, or a Smarter API key."""

CredentialStatus = Literal["expired", "expiring", "inactive", "never_used", "idle", "ok"]
"""A credential's status, the first that applies."""

EXPIRING_WITHIN_DAYS = 30
"""How many days before it expires a credential is said to be expiring."""

IDLE_AFTER_DAYS = 90
"""How many days without use make a credential idle."""


class CredentialRow(UsageReportModel):
    """A Secret or a Smarter API key: never its value, nor any part of it."""

    kind: CredentialKind
    credential_id: str = Field(..., description="The Secret's id, or the API key's public key id.")
    name: str
    user_profile_id: int = Field(..., description="Its owner's profile id, for the owner's detail.")
    username: str
    owner_is_active: bool = Field(..., description="Whether its owner may sign in.")
    account_id: int
    company_name: str
    created_at: datetime
    last_used_at: Optional[datetime] = Field(..., description="When a use of it was last recorded, or null for never.")
    expires_at: Optional[datetime] = Field(..., description="When it expires, or null for never.")
    used_by: Optional[int] = Field(..., description="How many resources a Secret is attached to; null for an API key.")
    status: CredentialStatus = Field(
        ..., description="A Secret that is attached to a resource is neither never_used nor idle."
    )


class CredentialTotals(UsageReportModel):
    """The rows of a credentials report, counted by kind, and by status."""

    secrets: int = 0
    api_keys: int = 0
    expired: int = 0
    expiring: int = 0
    inactive: int = 0
    never_used: int = 0
    idle: int = 0
    ok: int = 0


class CredentialsReport(UsageReportModel):
    """The credentials of the users whom the signed-in user may see, those that need attention first."""

    scope: UsageScope
    expiring_within_days: int = Field(..., description="How soon a credential that is expiring expires.")
    idle_after_days: int = Field(..., description="How long ago an idle credential was last used.")
    totals: CredentialTotals
    credentials: list[CredentialRow]


###############################################################################
# Latency
###############################################################################
LatencyKind = Literal["prompts", "commands"]
"""The requests that a latency report covers: those that wait for an LLM, or every other.

They are never added up: a prompt takes seconds and a command milliseconds, so a percentile of both would describe
neither.
"""

MAX_SLOWEST_REQUESTS = 20
"""The most requests that the list of the slowest has."""


class LatencyTimes(UsageReportModel):
    """
    How long a set of requests took.

    The times are of the requests that succeeded and have one: ``requests`` less ``errors`` less ``untimed``. A refused
    request is answered at once, so counting it would make a failing service look fast. Each time is a request's own,
    by the nearest-rank method, never an average of two, and null if there is none.
    """

    requests: int = Field(default=0, description="Every request, failed ones included.")
    errors: int = Field(default=0, description="Those that failed, with an HTTP status of 400 or more.")
    untimed: int = Field(
        default=0, description="Those that succeeded, and whose time isn't known, e.g. from before it was recorded."
    )
    median_ms: Optional[int] = Field(default=None, description="Half of the requests took this long or less.")
    p95_ms: Optional[int] = Field(default=None, description="95% of the requests took this long or less.")
    p99_ms: Optional[int] = Field(default=None, description="99% of the requests took this long or less.")


class LatencyPeriod(LatencyTimes):
    """How long the requests of a day, week, month or year took."""

    start: date = Field(..., description="The period's first day. A week starts on Monday.")


class LatencyResource(LatencyTimes):
    """How long the requests to one resource took."""

    kind: str = Field(..., description="The resource's kind, e.g. llmclient, or empty for requests that name none.")
    resource_id: Optional[int] = Field(..., description="Its id, or null for a deleted one.")
    name: str = Field(..., description="Its name, or empty for a deleted one.")


class LatencyCommand(LatencyTimes):
    """How long one command of one kind of resource took."""

    thing: str = Field(..., description="The kind of resource, e.g. Guardrail.")
    command: str = Field(..., description="The command, e.g. apply.")


class LatencyModel(LatencyTimes):
    """How long the prompts that one LLM answered took.

    One that called several LLMs counts as the first one's.
    """

    model: str = Field(..., description="The LLM, or empty if none was charged for, e.g. a prompt that was refused.")
    provider: str = Field(..., description="The name of the Provider that answered, or empty if it isn't known.")


class SlowRequest(UsageReportModel):
    """One of the slowest requests: never what its user, or an LLM, wrote."""

    key: str = Field(..., description="The key of its journal entry.")
    created_at: datetime = Field(..., description="When it was answered.")
    duration_ms: int
    status_code: int
    thing: str
    command: str
    resource_kind: str = Field(..., description="Its resource's kind, or empty.")
    resource_name: str = Field(..., description="Its resource's name, or empty.")
    model: str = Field(..., description="The LLM that answered, or empty.")
    username: str = Field(..., description="Who sent it, or empty if nobody signed in.")


class LatencyReport(UsageReportModel):
    """How long the requests of a range of days took, of those that the signed-in user may see."""

    scope: UsageScope
    kind: LatencyKind
    granularity: Granularity
    start: date
    end: date
    earliest: date = Field(..., description="The first day that a range may have: older requests are deleted.")
    journal_enabled: bool = Field(..., description="Whether the journal is being written.")
    totals: LatencyTimes
    periods: list[LatencyPeriod] = Field(..., description="Every period of the range, oldest first.")
    resources: list[LatencyResource] = Field(..., description="The slowest first, by their 95th percentile.")
    commands: list[LatencyCommand] = Field(..., description="The slowest first. Empty for a report of prompts.")
    models: list[LatencyModel] = Field(..., description="The slowest first. Empty for a report of commands.")
    slowest: list[SlowRequest] = Field(..., description="The slowest requests, failed ones included.")


class LatencyQuery(UsageReportModel):
    """The query string of the latency report."""

    kind: LatencyKind = "prompts"
    granularity: Granularity = "day"
    start: Optional[date] = Field(
        default=None, description="The first day. 30 days, 12 weeks, 12 months or 5 years by default."
    )
    end: Optional[date] = Field(default=None, description="The last day. Today, in UTC, by default.")


###############################################################################
# Errors
###############################################################################
ErrorsKind = Literal["all", "prompts", "commands"]
"""The requests that the errors report covers: every one, those that wait for an LLM, or every other."""

ErrorGroup = Literal["sign_in", "limits", "rejected", "server"]
"""Why a request failed, by its HTTP status.

- ``sign_in``: the caller isn't signed in, or may not do it (401 and 403);
- ``limits``: a spent budget, or too many requests (402 and 429);
- ``rejected``: any other 4xx, e.g. an invalid manifest or a resource that doesn't exist;
- ``server``: 500 or more, a failure of Smarter, or of an LLM provider.
"""

FAILED_REQUESTS_PAGE_SIZE = 50
"""How many requests a page of the failed ones has, by default."""

MAX_FAILED_REQUESTS_PAGE_SIZE = 200
"""The most requests that a page of the failed ones may have."""


class ErrorCounts(UsageReportModel):
    """A set of requests, and those that failed, by reason: the four :data:`ErrorGroup` counts add up to the errors."""

    requests: int = Field(default=0, description="Every request, failed or not.")
    errors: int = Field(default=0, description="Those that failed, with an HTTP status of 400 or more.")
    sign_in: int = Field(default=0, description="401 and 403: not signed in, or not allowed.")
    limits: int = Field(default=0, description="402 and 429: a spent budget, or too many requests.")
    rejected: int = Field(default=0, description="Any other 4xx, e.g. an invalid manifest.")
    server: int = Field(default=0, description="500 or more: Smarter failed, or an LLM provider did.")


class ErrorPeriod(ErrorCounts):
    """The failed requests of a day, week, month or year."""

    start: date = Field(..., description="The period's first day. A week starts on Monday.")


class ErrorStatusCount(UsageReportModel):
    """How many requests failed with one HTTP status."""

    status_code: int
    errors: int


class ErrorCommand(ErrorCounts):
    """The failed requests of one command of one kind of resource."""

    thing: str = Field(..., description="The kind of resource, e.g. Guardrail, or empty.")
    command: str = Field(..., description="The command, e.g. apply, or empty.")
    statuses: list[ErrorStatusCount] = Field(..., description="Its errors by HTTP status, the most first.")


class ErrorUser(ErrorCounts):
    """The failed requests of one user."""

    user_profile_id: Optional[int] = Field(..., description="The user's profile id, or null if nobody signed in.")
    username: str = Field(..., description="The user's name, or empty if nobody signed in.")


class ErrorAccount(ErrorCounts):
    """The failed requests of one account's users."""

    account_id: Optional[int] = Field(..., description="The account's id, or null if nobody signed in.")
    account_number: str
    company_name: str
    users: int = Field(..., description="How many of its users had a request that failed.")


class ErrorsReport(UsageReportModel):
    """
    The requests of a range of days that failed, of those that the signed-in user may see.

    ``commands``, ``users`` and ``accounts`` have only the rows with an error, the most errors first, so their errors
    add up to the totals', and their requests don't.
    """

    scope: UsageScope
    kind: ErrorsKind
    granularity: Granularity
    start: date
    end: date
    earliest: date = Field(..., description="The first day that a range may have: older requests are deleted.")
    journal_enabled: bool = Field(..., description="Whether the journal is being written.")
    totals: ErrorCounts
    periods: list[ErrorPeriod] = Field(..., description="Every period of the range, oldest first.")
    commands: list[ErrorCommand]
    users: list[ErrorUser] = Field(..., description="With a row, for a superuser, for the requests of nobody.")
    accounts: list[ErrorAccount] = Field(..., description="For a superuser only: empty for anyone else.")


class ErrorsQuery(UsageReportModel):
    """The query string of the errors report."""

    kind: ErrorsKind = "all"
    granularity: Granularity = "day"
    start: Optional[date] = Field(
        default=None, description="The first day. 30 days, 12 weeks, 12 months or 5 years by default."
    )
    end: Optional[date] = Field(default=None, description="The last day. Today, in UTC, by default.")


class FailedRequest(UsageReportModel):
    """A request that failed, and why: never its stack trace."""

    key: str = Field(..., description="The key of its journal entry.")
    created_at: datetime = Field(..., description="When it was answered.")
    user_profile_id: Optional[int] = Field(..., description="Who sent it, by profile id, or null if nobody signed in.")
    username: str = Field(..., description="Who sent it, or empty if nobody signed in.")
    thing: str
    command: str
    resource_kind: str = Field(..., description="Its resource's kind, or empty.")
    resource_name: str = Field(..., description="Its resource's name, or empty.")
    status_code: int
    error_class: str = Field(
        ..., description="The error's class, e.g. SAMBrokerErrorNotFound, or a provider's type of error, or empty."
    )
    message: str = Field(
        ..., description="What the caller was told, shortened, or empty. It may quote what the caller sent."
    )


class FailedRequestsPage(UsageReportModel):
    """A page of the requests that failed, the newest first."""

    scope: UsageScope
    requests: list[FailedRequest]
    next_cursor: Optional[str] = Field(..., description="The next page's before, or null on the last page.")


class FailedRequestsQuery(UsageReportModel):
    """The query string of a page of the requests that failed."""

    kind: ErrorsKind = "all"
    group: Optional[ErrorGroup] = Field(default=None, description="Only those that failed for this reason.")
    start: Optional[date] = Field(default=None, description="The first day. 30 days by default.")
    end: Optional[date] = Field(default=None, description="The last day. Today, in UTC, by default.")
    before: Optional[str] = Field(
        default=None, description="The nextCursor of the previous page. By default, the newest."
    )
    limit: int = Field(default=FAILED_REQUESTS_PAGE_SIZE, ge=1, le=MAX_FAILED_REQUESTS_PAGE_SIZE)


RESPONSE_MODELS: tuple[type[BaseModel], ...] = (
    AccountUsersReport,
    AccountChoices,
    UserDetailReport,
    AccountSummaryReport,
    AccountDetailReport,
    ClassProgressReport,
    StudentProgressReport,
    BudgetHistoryReport,
    CredentialsReport,
    LatencyReport,
    ErrorsReport,
    FailedRequestsPage,
)
"""The api's responses, whose schemas describe what the api sends.

Their dependencies are included with them.
"""

REQUEST_MODELS: tuple[type[BaseModel], ...] = (
    AccountUsersQuery,
    AccountChoicesQuery,
    UserDetailQuery,
    AccountSummaryQuery,
    AccountDetailQuery,
    ClassProgressQuery,
    StudentProgressQuery,
    LatencyQuery,
    ErrorsQuery,
    FailedRequestsQuery,
)
"""The api's requests."""


def contract_schema() -> SmarterDictType:
    """The contract's JSON Schema (draft 2020-12): one definition, in ``$defs``, per model."""
    models = [(model, "serialization") for model in RESPONSE_MODELS]
    models += [(model, "validation") for model in REQUEST_MODELS]
    _, schema = models_json_schema(
        models,  # type: ignore[arg-type]
        title="Smarter account reports api contract",
        description=(
            "The requests and responses of the account reports: the user list, the account choices, a user's "
            "detail, the account summary, an account's detail, a class's and a student's progress, the budget "
            "history, the credentials, the latency, and the errors. Generated from "
            "smarter.apps.core.account.api.web.reports.contract; do not edit."
        ),
    )
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": SCHEMA_ID, **schema}


def contract_schema_json() -> str:
    """The contract's JSON Schema, as the text of ``account-reports.schema.json``."""
    return json.dumps(contract_schema(), indent=2, sort_keys=True) + "\n"


__all__ = [
    "BUDGET_HISTORY_PERIODS",
    "EXPIRING_WITHIN_DAYS",
    "FAILED_REQUESTS_PAGE_SIZE",
    "IDLE_AFTER_DAYS",
    "INACTIVE_AFTER_DAYS",
    "MAX_ACCOUNT_CHOICES",
    "MAX_FAILED_REQUESTS_PAGE_SIZE",
    "MAX_FILTER_LENGTH",
    "MAX_SLOWEST_REQUESTS",
    "MONTH_PATTERN",
    "REQUEST_MODELS",
    "RESPONSE_MODELS",
    "SCHEMA_ID",
    "SCHEMA_PATH",
    "AccountActivity",
    "AccountChoice",
    "AccountChoices",
    "AccountChoicesQuery",
    "AccountDetailQuery",
    "AccountDetailReport",
    "AccountSummaryQuery",
    "AccountSummaryReport",
    "AccountSummaryRow",
    "AccountUser",
    "AccountUsersBand",
    "AccountUsersQuery",
    "AccountUsersReport",
    "BudgetActionName",
    "BudgetHistoryPeriod",
    "BudgetHistoryReport",
    "BudgetHistoryRow",
    "BudgetHistoryTotals",
    "BudgetPeriodName",
    "BudgetUnitName",
    "ClassProgressPeriod",
    "ClassProgressQuery",
    "ClassProgressReport",
    "ClassProgressTotals",
    "CredentialKind",
    "CredentialRow",
    "CredentialStatus",
    "CredentialTotals",
    "CredentialsReport",
    "ErrorAccount",
    "ErrorCommand",
    "ErrorCounts",
    "ErrorGroup",
    "ErrorPeriod",
    "ErrorStatusCount",
    "ErrorUser",
    "ErrorsKind",
    "ErrorsQuery",
    "ErrorsReport",
    "FailedRequest",
    "FailedRequestsPage",
    "FailedRequestsQuery",
    "LatencyCommand",
    "LatencyKind",
    "LatencyModel",
    "LatencyPeriod",
    "LatencyQuery",
    "LatencyReport",
    "LatencyResource",
    "LatencyTimes",
    "OwnedResource",
    "ProgressCounts",
    "ProgressGranularity",
    "ProgressMilestone",
    "ProgressStatus",
    "ResourceCount",
    "SlowRequest",
    "StudentFailure",
    "StudentMilestone",
    "StudentProgress",
    "StudentProgressPeriod",
    "StudentProgressQuery",
    "StudentProgressReport",
    "UserDetailQuery",
    "UserDetailReport",
    "UserUsageMonth",
    "UserUsageTotals",
    "contract_schema",
    "contract_schema_json",
]
