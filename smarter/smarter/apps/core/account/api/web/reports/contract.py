"""
The contract of the account reports: the requests and responses of their api, as Pydantic models.

The web console's Reports page answers questions about an organization's people and accounts: who uses the platform
and what it costs, how a class progresses, which budgets run out, which credentials expire, and what is slow or fails.
Each report is an endpoint under ``/api/web/account/reports/``, and each of its responses is one of these models. The
JSON is camelCase.

**What it provides**

- **Users**: :class:`AccountUsersReport`, every user that the signed-in user may see, by account;
  :class:`AccountChoices`, the suggestions of its Account filter; and :class:`UserDetailReport`, one user, their usage
  by month and the resources that they own.
- **Accounts**: :class:`AccountSummaryReport`, one row per account for one month, and :class:`AccountDetailReport`,
  one account.
- **Classes**: :class:`ClassProgressReport`, one row per student of an account, and :class:`StudentProgressReport`,
  one student.
- **Budgets**: :class:`BudgetHistoryReport`, the spending of each resource that has a budget, in the last billing
  periods.
- **Credentials**: :class:`CredentialsReport`, every Secret and Smarter API key, with when it was last used and when
  it expires, but never its value.
- **Requests**: :class:`LatencyReport`, how long requests took; :class:`ErrorsReport`, how many failed and why; and
  :class:`FailedRequestsPage`, those that failed, one by one.
- **Schema**: :func:`contract_schema`, the JSON Schema of all of them.

**How it works**

The views in :mod:`smarter.apps.backoffice.console.api.web.reports.views` validate the query string with a
``...Query`` model, build the report, and return it. The numbers have two sources:

- **Usage and cost** are the charges of a user's profile: every LLM call that they made, from any LLMClient, Proxy or
  Guardrail. Budgets read the same charges, so a report and a budget agree.
- **Progress, latency and errors** come from the Smarter Journal, which is written only while an operator has turned
  it on. The reports say so in ``journalEnabled``. Old entries are deleted, and ``earliest`` is the first day for
  which there can be any.

**Who sees what**

Each report has a ``scope``. A superuser sees every account (``all``), an account administrator their own account
(``account``), and any other user only themselves (``own``).

**The schema**

``manage.py export_account_reports_schema`` writes the models' JSON Schema to ``account-reports.schema.json``, beside
this module, and the web console generates its TypeScript types from it (``make account-reports-contract``). A test
fails if the file is out of date. The module imports nothing of Django, so that the schema can be generated from it
alone.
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
"""The file with the contract's JSON Schema, which is committed to the repository."""
SCHEMA_ID = smarter_schema_id("account-reports.schema.json")

MAX_FILTER_LENGTH = 255
"""The longest text that a filter accepts, in characters: the length of the longest company name."""

MAX_ACCOUNT_CHOICES = 20
"""The largest number of accounts that the Account filter suggests."""

MONTH_PATTERN = r"^[0-9]{4}-(0[1-9]|1[0-2])$"
"""The form of a month in the query of the account summary: ``YYYY-MM``."""


class UserUsageTotals(UsageReportModel):
    """
    The usage of LLMs, added up: how many calls there were, how many tokens they used, and what they cost.

    The account reports use it for a user, an account, a month or a whole report, and several of their rows have these
    fields themselves. The sums include every call that was charged, whether it came from an LLMClient, a Proxy or a
    Guardrail.

    **Fields**

    - ``requests``: the number of LLM calls. One prompt can cause several.
    - ``promptTokens``, ``completionTokens`` and ``totalTokens``: the tokens that were sent to the LLMs, those that
      they generated, and both.
    - ``cost``: the cost of the tokens in USD, at the prices that the platform has for the LLMs.
    """

    requests: int = Field(default=0, description="The LLM calls.")
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost: float = Field(default=0.0, description="The cost of the tokens, in USD, at Smarter's LLM prices.")


class AccountUser(UserUsageTotals):
    """
    One user of an account in the user list, with their usage in that account since they joined it.

    It stands for the user's membership of the account, such as an employee of a company or a student of a class
    section.

    An ``AccountUsersBand`` has one for each user of the account. Someone who belongs to several accounts is in the
    band of each, with the usage of that account only.

    **Fields**

    - ``userProfileId``: identifies the user in this account. The user's own report is at
      ``/api/web/account/reports/user/<userProfileId>/``.
    - ``fullName``: the first and last name. It is empty if the user hasn't given one.
    - ``isActive``: whether the user can sign in.
    - ``isAccountAdmin``: whether the user administers this account.
    - ``dateJoined``: when the user joined this account.
    - ``lastLogin``: when the user last signed in to the platform, or null if they never did.
    """

    user_profile_id: int = Field(..., description="The user's profile id in the account, for the user's detail.")
    username: str
    full_name: str = Field(..., description="The user's first and last names, or empty.")
    email: str
    is_active: bool = Field(..., description="Whether the user may sign in.")
    is_account_admin: bool = Field(..., description="Whether the user administers the account.")
    date_joined: datetime = Field(..., description="When the user joined the account.")
    last_login: Optional[datetime] = Field(..., description="When the user last signed in, or null if never.")


class AccountUsersBand(UsageReportModel):
    """
    One account of the user list, with its users and the sum of their usage.

    An account is a group of users who belong together, such as a company, a functional area or a class section, and
    ``companyName`` is the name of that group.

    An ``AccountUsersReport`` groups the users by account, and this is one of the groups. An account that has no users
    is left out.

    ``isActive`` is about the account: the Providers of an inactive one answer no prompts. ``totals`` is the lifetime
    usage of all of its ``users``, who are sorted by username.
    """

    account_id: int
    account_number: str
    company_name: str
    is_active: bool = Field(..., description="Whether the account is active.")
    totals: UserUsageTotals
    users: list[AccountUser] = Field(..., description="Its users, by username.")


class AccountUsersReport(UsageReportModel):
    """
    The user list: every user that the signed-in user may see, grouped by account, with their usage.

    It is the response of ``GET /api/web/account/reports/users/``, and shows who has access, who still signs in, and
    what each user has spent since they joined.

    **Fields**

    - ``scope``: whose users the report has: ``all`` for a superuser, ``account`` for the administrator of an account,
      or ``own`` for any other user, who sees only themselves.
    - ``account``: the text that the company names had to contain, from the ``AccountUsersQuery``. It is null if they
      weren't filtered.
    - ``users``: how many users the report has. Someone who is in two of the accounts counts twice.
    - ``totals``: the usage of all of them.
    - ``accounts``: the groups, by company name.
    """

    scope: UsageScope
    account: Optional[str] = Field(
        ..., description="The Account filter: only the accounts whose company name contains it, or null for all."
    )
    users: int = Field(..., description="The users of every band.")
    totals: UserUsageTotals
    accounts: list[AccountUsersBand] = Field(..., description="The bands, by company name.")


class AccountUsersQuery(UsageReportModel):
    """
    The query string of the user list, ``GET /api/web/account/reports/users/``.

    ``account`` limits the list to the accounts whose company name contains the text, in upper or lower case. Without
    it, the list has every account that the signed-in user may see.
    """

    account: Optional[str] = Field(
        default=None,
        max_length=MAX_FILTER_LENGTH,
        description="Only the accounts whose company name contains this, ignoring case.",
    )


class AccountChoice(UsageReportModel):
    """
    An account that the Account filter of a report suggests while the user types.

    An ``AccountChoices`` response has them. The filter itself takes a part of the ``companyName``. ``accountId`` and
    ``accountNumber`` identify the account for the reports about a single account, and tell apart two accounts with
    similar names.
    """

    account_id: int
    account_number: str
    company_name: str


class AccountChoices(UsageReportModel):
    """
    The accounts that the Account filter suggests: the response of ``GET /api/web/account/reports/accounts/``.

    ``query`` is the text that was typed. A client that sends a request for each keystroke can compare it with the
    current text, and ignore a response that arrives late. ``accounts`` has at most 20 accounts whose company name
    contains the text, by company name, of those that the signed-in user may see.
    """

    query: str = Field(..., description="The text that the user typed.")
    accounts: list[AccountChoice] = Field(
        ..., description=f"The accounts that contain it, by company name, at most {MAX_ACCOUNT_CHOICES}."
    )


class AccountChoicesQuery(UsageReportModel):
    """
    The query string of the account suggestions, ``GET /api/web/account/reports/accounts/``.

    ``q`` is any part of a company name, in upper or lower case. If it is empty, the response has the first accounts
    by name.
    """

    q: str = Field(
        default="",
        max_length=MAX_FILTER_LENGTH,
        description="The text that the user typed: the start of, or any part of, a company name.",
    )


class UserUsageMonth(UserUsageTotals):
    """
    The usage of a user, or of an account, in one calendar month.

    It is one of the ``months`` of a ``UserDetailReport`` or an ``AccountDetailReport``. A month without usage is
    included with zeros. ``start`` and ``end`` are its first and last day. In the current month, the ``end`` is the
    last day of the report, so the month isn't complete.
    """

    start: date = Field(..., description="The month's first day.")
    end: date = Field(..., description="The month's last day.")


class OwnedResource(UserUsageTotals):
    """
    A resource that a user owns, such as an LLMClient or a Secret, with the usage of that resource since it was created.

    The user's and the student's detail reports list them. The usage counts every call that used the resource, whoever
    made it. A shared LLMClient can therefore have a higher usage than its owner, and the resources' usage doesn't add
    up to the user's.

    **Fields**

    - ``kind``: the kind of resource, e.g. ``LLMClient``, ``Secret`` or ``SmarterAuthToken``, which is a Smarter API
      key.
    - ``resourceId``: the resource's id. It is null for a kind whose ids aren't numbers, such as an API key.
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
    One user of an account: who they are, their usage by month, and the resources that they own.

    It is the response of ``GET /api/web/account/reports/user/<userProfileId>/``, which the web console requests when
    an administrator opens a user in the user list. A user may open their own.

    **Fields**

    - ``scope``: whose users the signed-in user may see: ``all``, ``account`` or ``own``.
    - ``isActive``: whether the user can sign in.
    - ``dateJoined``: when the user joined the account.
    - ``lastLogin``: when the user last signed in, or null if they never did.
    - ``start`` and ``end``: the range of the report. Its first month is always reported from its first day.
    - ``lifetime``: the user's usage since they joined the account, whatever the range.
    - ``totals``: the usage in the range, which is the sum of the ``months``.
    - ``months``: the usage of each month of the range, the oldest first.
    - ``resources``: what the user owns, by kind and name.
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
    """
    The query string of a user's report, ``GET /api/web/account/reports/user/<userProfileId>/``: the range of days.

    Without a ``start``, the report covers the last 12 months, and without an ``end``, it ends today. Usage is
    reported by month, so the report starts on the first day of the month in which ``start`` is.
    """

    start: Optional[date] = Field(
        default=None, description="The range's first day, or null for the last 12 months. Its month is reported whole."
    )
    end: Optional[date] = Field(default=None, description="The range's last day, or null for today.")


class AccountSummaryRow(UserUsageTotals):
    """
    One account of the account summary, with its users and its usage in the month.

    An account can stand for a company, a functional area such as Finance, a class section, or any other group of
    users. Each row therefore says how much one such group uses the platform. ``companyName`` is the name of the
    group.

    An ``AccountSummaryReport`` has one for each account that the signed-in user may see. The usage is every LLM call
    that was charged to the account, from any of its users.

    **Fields**

    - ``isActive``: whether the account is active.
    - ``lastActivity``: the account's last LLM call or its users' last sign-in, whichever is later. It can be in any
      month, not only the one that the report is about, and is null if there is neither.
    - ``users``: how many users the account has now.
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
    """
    Every account that the signed-in user may see, with its usage in one month.

    It is the response of ``GET /api/web/account/reports/account-summary/``, and shows which accounts are in use and
    what each costs. A user who is neither a superuser nor an account administrator gets a report without accounts.

    **Fields**

    - ``scope``: which accounts the report has: ``all`` for a superuser, or ``account`` for the administrator of one.
    - ``month``: the month, as ``YYYY-MM``. ``start`` and ``end`` are its first and last day.
    - ``account``: the text that the company names had to contain, or null if they weren't filtered.
    - ``users`` and ``totals``: the users and the usage of all of the ``accounts``, which are sorted by company name.
    """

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
    """
    The query string of the account summary, ``GET /api/web/account/reports/account-summary/``.

    ``month`` is the month to report, as ``YYYY-MM``. The default is the current month, in UTC. ``account`` limits the
    report to the accounts whose company name contains the text, in upper or lower case.
    """

    month: Optional[str] = Field(
        default=None, pattern=MONTH_PATTERN, description="The month, YYYY-MM, or null for this month, in UTC."
    )
    account: Optional[str] = Field(
        default=None,
        max_length=MAX_FILTER_LENGTH,
        description="Only the accounts whose company name contains this, ignoring case.",
    )


class ResourceCount(UsageReportModel):
    """
    How many resources of one kind the users of an account own.

    An ``AccountDetailReport`` has one for every kind of resource, including the kinds with a ``count`` of 0. ``kind``
    is e.g. ``LLMClient``, ``Secret`` or ``SmarterAuthToken``, which is a Smarter API key.
    """

    kind: str = Field(..., description="The resources' model, e.g. LLMClient, Secret or SmarterAuthToken.")
    count: int


class AccountActivity(UsageReportModel):
    """
    Something that a user of an account did recently: one command, such as applying a manifest or sending a prompt.

    An ``AccountDetailReport`` has the latest 10, from the Smarter Journal. They are the same entries that the Recent
    Activity list of the web console's dashboard shows.

    **Fields**

    - ``username``: who did it, or null if nobody was signed in.
    - ``command`` and ``thing``: what was done, and to which kind of resource, e.g. ``apply`` and ``Plugin``.
    - ``statusCode``: the HTTP status of the response. From 400, the command failed.
    - ``totalTokens``: the tokens that a prompt used. It is null for anything else, and for a prompt whose usage
      wasn't reported.
    """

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
    One account: its settings, its users and resources, its recent activity, and its usage by month.

    An account is a group of users who belong together: a company, a functional area such as Finance, a class section,
    or any other organizational unit. The report shows whether that group works with the platform, what it has built,
    and what it costs. ``companyName`` is the name of the group.

    It is the response of ``GET /api/web/account/reports/account/<accountId>/``, which the web console requests when
    someone opens an account in the account summary. The usage is every LLM call that was charged to the account, from
    any of its users.

    **Fields**

    - ``isActive``: whether the account is active. ``isDefaultAccount``: whether it is the organization's default
      account.
    - ``parent``: the company name of the account above it, or null.
    - ``users``: how many users it has. ``lastLogin``: when one of them last signed in, or null if none ever did.
    - ``lastActivity``: the account's last LLM call or its users' last sign-in, whichever is later, or null if there
      is neither.
    - ``pendingDeployments``: how many of its LLMClients aren't deployed.
    - ``resources``: how many resources of each kind its users own.
    - ``activity``: the latest commands of its users, the newest first. ``journalEnabled`` says whether commands are
      being recorded. While they aren't, nothing new is added.
    - ``start`` and ``end``: the range of the report. ``totals`` is the usage in the range, and ``months`` that of
      each month, the oldest first.
    - ``lifetime``: the usage since the account was created, whatever the range.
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
    """
    The query string of an account's report, ``GET /api/web/account/reports/account/<accountId>/``: the range of days.

    It is the same as for a user's report. Without a ``start``, the report covers the last 12 months, and without an
    ``end``, it ends today. The first month is always reported from its first day.
    """


###############################################################################
# Class progress
###############################################################################
ProgressGranularity = Literal["day", "week"]
"""The length of each period of a progress report."""

ProgressStatus = Literal["not_started", "active", "inactive", "unknown"]
"""
Whether a student is working, as far as Smarter can tell.

- ``active``: they sent a request in the last :data:`INACTIVE_AFTER_DAYS` days.
- ``inactive``: they have done something, but not in those days.
- ``not_started``: they have done nothing, though they may have signed in.
- ``unknown``: nothing is recorded about them, and the journal isn't being written, so Smarter can't tell whether they
  have started.
"""

ProgressMilestone = Literal[
    "joined", "first_request", "first_manifest", "first_prompt", "first_llmclient", "first_deployment"
]
"""A step that a student reaches in a course, in the usual order: from joining the account to deploying an LLMClient."""

INACTIVE_AFTER_DAYS = 7
"""The number of days without a request after which a student counts as inactive."""


class ProgressCounts(UsageReportModel):
    """
    How much a student, or a class, did: the number of requests of each kind, from the Smarter Journal.

    The progress reports use these fields for a student, for a day or week, and for a whole class. ``requests`` is all
    of the requests, and the others are parts of it, so they don't add up to it.

    **Fields**

    - ``prompts``: the prompts sent to an LLMClient or a Proxy, including those that failed.
    - ``manifestsApplied``: the manifests that were applied successfully.
    - ``rejected``: the requests that were refused because of what the student sent, such as an invalid manifest: an
      HTTP status from 400 to 499, except 402 and 429.
    - ``platformErrors``: the failures that weren't the student's fault: an HTTP status of 500 or more, a spent budget
      (402), or too many requests (429).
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
    """
    One student of a class: whether they have started, when they were last active, and how much they did.

    A ``ClassProgressReport`` has one row for each student, and a ``StudentProgressReport`` has that of its student.
    The numbers of requests, ``daysActive`` and ``cost`` are for the range of the report. Everything else is as it is
    now.

    **Fields**

    - ``userProfileId``: identifies the student in the account. Their own report is at
      ``/api/web/account/reports/student-progress/<userProfileId>/``.
    - ``inOtherAccounts``: whether the user also belongs to other accounts. The journal records who sent a request but
      not for which account, so their requests in all of their accounts are counted here.
    - ``status``: ``active`` if they sent a request in the last 7 days, ``inactive`` if they did something but not in
      those days, ``not_started`` if they have done nothing, or ``unknown`` if nothing is recorded because the journal
      isn't being written.
    - ``lastLogin``, ``firstPrompt`` and ``lastActive``: their last sign-in, and their first prompt and last request
      in the journal. Each is null if there is none.
    - ``daysActive``: the number of days, in UTC, on which they sent a request.
    - ``llmclients`` and ``llmclientsDeployed``: the LLMClients that they own, and how many of those are deployed.
    - ``cost``: the cost of their LLM calls in this account, in USD.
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
    A whole class in numbers: how many students there are, how far they have come, and how much they did.

    It is the ``totals`` of a ``ClassProgressReport``. A student who is in two of the accounts of the report has two
    rows, but is counted once here, with the status that is the furthest along. Their LLMClients and their cost are
    those of both rows.

    **Fields**

    - ``students``: the number of students. ``notStarted``, ``active``, ``inactive`` and ``unknown`` divide them by
      status.
    - ``prompted``: how many have ever sent a prompt.
    - ``built`` and ``deployed``: how many own an LLMClient, and how many own one that is deployed.
    - ``llmclients`` and ``llmclientsDeployed``: the number of LLMClients that the students own, and how many of those
      are deployed.
    - ``cost``: the cost of their LLM calls in the range of the report, in USD.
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
    """
    What a class did on one day or in one week of a progress report.

    The ``periods`` of a ``ClassProgressReport`` are these, one for every day or week of the range, including those
    without requests. ``start`` is the period's first day. A week starts on Monday. ``activeStudents`` is how many
    students sent at least one request in the period.
    """

    start: date = Field(..., description="The period's first day. A week starts on Monday.")
    active_students: int = Field(default=0, description="The students with a request in it.")


class ClassProgressReport(UsageReportModel):
    """
    The progress of a class: one row for each student, and the class as a whole.

    An account can stand for any group of users. This report is for one that stands for a class section, such as
    Biology 101, Section 2, whose users are its students. It works for any other account too, such as a team that is
    learning to use Smarter.

    It is the response of ``GET /api/web/account/reports/class-progress/``. An instructor uses it to find the students
    who haven't started or have stopped, who come first in the list. A user who isn't an administrator sees only
    themselves.

    Inactive users and test users are left out, and so are the account's administrators, unless the
    ``ClassProgressQuery`` asks for them.

    **Fields**

    - ``childAccounts``: how many accounts there are under this one that the signed-in user may see.
      ``includeChildren`` says whether their students are in the report.
    - ``earliest``: the first day that a range can include. Older requests have been deleted.
    - ``journalEnabled``: whether requests are being recorded. While they aren't, nothing new is counted, and a
      student without any earlier activity is ``unknown``.
    - ``inactiveAfterDays``: the number of days without a request after which a student counts as inactive.
    - ``periods``: each day or week of the range, the oldest first.
    - ``students``: those who haven't started, then the unknown, the inactive and the active ones, each group by
      username.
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
    """
    What one student did on one day or in one week of a progress report.

    The ``periods`` of a ``StudentProgressReport`` are these, one for every day or week of the range, including those
    without requests. ``start`` is the period's first day. A week starts on Monday.
    """

    start: date = Field(..., description="The period's first day. A week starts on Monday.")


class StudentMilestone(UsageReportModel):
    """
    One of the six steps of a course, such as sending a first prompt, and whether a student has reached it.

    A ``StudentProgressReport`` always has all six, in the order in which students usually reach them.

    **Fields**

    - ``milestone``: ``joined`` the account, sent the ``first_request``, applied the ``first_manifest``, sent the
      ``first_prompt``, created the ``first_llmclient``, or made the ``first_deployment``.
    - ``reached``: whether the student has reached it, at any time.
    - ``reachedAt``: when they did. It can be null for a milestone that was reached, because the time isn't always
      recorded. An LLMClient that was deployed from the web console, for example, has none.
    """

    milestone: ProgressMilestone
    reached: bool
    reached_at: Optional[datetime]


class StudentFailure(UsageReportModel):
    """
    A kind of request that failed for a student, and how often, which shows an instructor where the student is stuck.

    The ``failures`` of a ``StudentProgressReport`` are these, the most frequent first. For example, 12 ``requests``
    with the ``command`` ``apply``, the ``thing`` ``Plugin`` and the ``statusCode`` 400 mean that 12 attempts to apply
    a Plugin manifest were refused. The text of the requests isn't included.
    """

    thing: str = Field(..., description="The kind of resource, e.g. LLMClient.")
    command: str = Field(..., description="The command, e.g. apply or prompt.")
    status_code: int
    requests: int


class StudentProgressReport(UsageReportModel):
    """
    The progress of one student: what they did by day or week, the milestones that they reached, and what failed.

    It is the response of ``GET /api/web/account/reports/student-progress/<userProfileId>/``. An instructor opens it
    from the class's report. A student may see their own. It never contains what the student or an LLM wrote.

    **Fields**

    - ``student``: the student's row of the class's report, for the range of this one.
    - ``earliest``: the first day that a range can include. Older requests have been deleted.
    - ``journalEnabled``: whether requests are being recorded. While they aren't, nothing new is counted.
    - ``inactiveAfterDays``: the number of days without a request after which a student counts as inactive.
    - ``milestones``: the six steps of a course, reached or not.
    - ``periods``: each day or week of the range, the oldest first.
    - ``failures``: the requests of the range that failed, by kind of resource, command and HTTP status, the most
      frequent first.
    - ``resources``: what the student owns now, by kind and name.
    """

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
    """
    The query string of a student's progress, ``GET /api/web/account/reports/student-progress/<userProfileId>/``.

    ``granularity`` is the length of a period, ``day`` or ``week``. Without a ``start``, the report covers 30 days or
    12 weeks, and without an ``end``, it ends today, in UTC.
    """

    granularity: ProgressGranularity = "day"
    start: Optional[date] = Field(default=None, description="The first day. 30 days, or 12 weeks, by default.")
    end: Optional[date] = Field(default=None, description="The last day. Today, in UTC, by default.")


class ClassProgressQuery(StudentProgressQuery):
    """
    The query string of a class's progress, ``GET /api/web/account/reports/class-progress/``.

    The range and the ``granularity`` are the same as for a student's progress.

    **Fields**

    - ``account``: the id of the account that is the class. By default, it is the signed-in user's own.
    - ``includeChildren``: whether to add the students of the accounts under it. It has an effect only for a
      superuser, because an administrator sees only their own account.
    - ``includeAdministrators``: whether to add the accounts' administrators, who aren't students.
    """

    account: Optional[int] = Field(
        default=None, description="The class's account, by id, or null for the signed-in user's own."
    )
    include_children: bool = Field(default=False, description="Whether to include the accounts under it.")
    include_administrators: bool = Field(default=False, description="Whether to include the administrators.")


BudgetPeriodName = Literal["hour", "day", "week", "month"]
"""The length of a budget's billing period, at the end of which its periodic spending starts again from zero."""

BudgetUnitName = Literal["cost", "tokens"]
"""What the limits of a budget measure: ``cost``, in USD, or ``tokens``, the total number of tokens."""

BudgetActionName = Literal["block", "warn"]
"""What happens when a budget's limit is reached: ``block`` refuses further charges; ``warn`` only warns."""

BUDGET_HISTORY_PERIODS = 12
"""The largest number of billing periods in a budget's history, including the current one."""


class BudgetHistoryPeriod(UsageReportModel):
    """
    What a resource spent in one billing period of its budget, compared with the budget's limit.

    The ``periods`` of a ``BudgetHistoryRow`` are these. The limit is the current one, even for an earlier period in
    which it was different.

    **Fields**

    - ``start``: the beginning of the period. A week starts on Monday.
    - ``actual``: what was spent, in the budget's unit: USD or tokens. In the period in which the budget was attached,
      it counts from that moment.
    - ``percent``: the spending as a percentage of the periodic limit, or null if the budget has no such limit.
    - ``isOver``: whether the spending reached the periodic limit.
    """

    start: datetime = Field(..., description="The period's beginning. A week starts on Monday.")
    actual: float = Field(..., description="The spending, in the budget's unit, from when the budget was attached.")
    percent: Optional[float] = Field(..., description="The spending's share of the periodic limit, or null for none.")
    is_over: bool = Field(..., description="Whether the spending reached the periodic limit.")


class BudgetHistoryRow(UsageReportModel):
    """
    A budget that is attached to a resource, and what the resource has spent against it, now and in earlier periods.

    A budget limits what something may spend on LLMs: for example, 5 USD a month for each student of a class, or a
    million tokens a day for a public LLMClient.

    A ``BudgetHistoryReport`` has one for each attachment. A budget that is attached to three users has three rows,
    because each user spends separately.

    **Fields**

    - ``constraintId``: identifies the attachment of the budget to the resource.
    - ``resourceKind`` and ``resourceName``: what the budget limits, e.g. a ``UserProfile`` and its username. The name
      is empty for a resource that was deleted.
    - ``period``, ``unit`` and ``action``: the length of a billing period; what the limits measure, ``cost`` in USD or
      ``tokens``; and what happens at a limit, ``block`` or ``warn``.
    - ``startDate`` and ``expiresAt``: when the budget began to apply to the resource, and when it stops, or null if
      it doesn't.
    - ``isActive``, ``isExpired`` and ``isLocked``: whether the budget is enforced, whether its time is over, and
      whether it is blocking charges at this moment.
    - ``periodicLimit``, ``periodicActual`` and ``periodicPercent``: the limit of one billing period, the spending in
      the current one, and the percentage. The limit and the percentage are null if there is no such limit.
    - ``absoluteLimit``, ``absoluteActual`` and ``absolutePercent``: the same for all of the spending since the budget
      was attached. All are null without an absolute limit.
    - ``isOver``: whether the spending has reached either limit now.
    - ``warnedAt`` and ``exceededAt``: when a warning was last sent, and when a limit was last reached. Each is null
      if it never happened.
    - ``periods`` and ``periodsOver``: the last 12 billing periods, the oldest first, and how many of them reached the
      periodic limit. There are fewer for a budget that was attached later. An hourly budget has only those of the
      current month, because older usage is kept by day.
    """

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
    """
    The rows of a budget history, counted by how their spending stands.

    It is the ``totals`` of a ``BudgetHistoryReport``. A row can be in more than one count.

    **Fields**

    - ``attached``: all rows, one for each resource that has a budget.
    - ``overNow``: those whose spending has reached a limit now.
    - ``locked``: those that a budget is blocking now.
    - ``withOverruns``: those with at least one period that reached the periodic limit.
    """

    attached: int = Field(default=0, description="The resources with a budget: the rows.")
    over_now: int = Field(default=0, description="Those whose spending has reached a limit now.")
    locked: int = Field(default=0, description="Those that a budget blocks now.")
    with_overruns: int = Field(default=0, description="Those with a period that reached its limit.")


class BudgetHistoryReport(UsageReportModel):
    """
    Every budget that is attached to a resource, with its spending in the last billing periods.

    It is the response of ``GET /api/web/account/reports/budget-history/``. An administrator uses it to see which
    budgets are too small, and who is close to being blocked. It has the resources that the signed-in user may see,
    according to its ``scope``.

    ``budgets`` has first those whose spending has reached a limit now, and then those that reached it in the most
    periods. ``totals`` counts them.
    """

    scope: UsageScope
    totals: BudgetHistoryTotals
    budgets: list[BudgetHistoryRow]


CredentialKind = Literal["secret", "apikey"]
"""The kinds of credential: a Secret, or a Smarter API key."""

CredentialStatus = Literal["expired", "expiring", "inactive", "never_used", "idle", "ok"]
"""
The state of a credential: the first of these that applies.

- ``expired``: its expiration date has passed.
- ``expiring``: it expires within :data:`EXPIRING_WITHIN_DAYS` days.
- ``inactive``: it has been turned off.
- ``never_used``: no use of it was ever recorded.
- ``idle``: it was last used more than :data:`IDLE_AFTER_DAYS` days ago.
- ``ok``: none of these. A Secret that is attached to a resource is ``ok`` even if no use of it was recorded.
"""

EXPIRING_WITHIN_DAYS = 30
"""The number of days before its expiration from which a credential is reported as ``expiring``."""

IDLE_AFTER_DAYS = 90
"""The number of days without use after which a credential is reported as ``idle``."""


class CredentialRow(UsageReportModel):
    """
    A Secret or a Smarter API key: who owns it, when it was last used, and when it expires.

    Its value is never included.

    A Secret is something confidential that Smarter keeps for its owner, such as the password of a database or the API
    key of an LLM provider. A Smarter API key lets a program use Smarter as its owner. Either gives access to whoever
    has it, so an old one that nobody uses is a risk.

    A ``CredentialsReport`` has one for each credential.

    **Fields**

    - ``kind``: ``secret`` or ``apikey``.
    - ``credentialId``: the id of the Secret, or the key id of the API key, which is public.
    - ``userProfileId`` and ``username``: the owner. ``ownerIsActive`` is whether they can still sign in. The
      credential of someone who can't may no longer be needed.
    - ``lastUsedAt``: when a use of it was last recorded, or null if none was. Not every use is: a Proxy that reads a
      Secret doesn't record it.
    - ``expiresAt``: when it expires, or null if it doesn't.
    - ``usedBy``: the number of resources to which a Secret is attached. It is null for an API key.
    - ``status``: the first of these that applies: ``expired``; ``expiring``, within 30 days; ``inactive``;
      ``never_used``; ``idle``, not used for 90 days; or ``ok``. A Secret that is attached to a resource is neither
      ``never_used`` nor ``idle``.
    """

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
    """
    The rows of a credentials report, counted by kind and by status.

    It is the ``totals`` of a ``CredentialsReport``. ``secrets`` and ``apiKeys`` add up to the number of rows, and so
    do the other six, because each credential has one status. ``CredentialRow`` describes the statuses.
    """

    secrets: int = 0
    api_keys: int = 0
    expired: int = 0
    expiring: int = 0
    inactive: int = 0
    never_used: int = 0
    idle: int = 0
    ok: int = 0


class CredentialsReport(UsageReportModel):
    """
    Every Secret and Smarter API key of the users whom the signed-in user may see, with those that need attention first.

    It is the response of ``GET /api/web/account/reports/credentials/``. An administrator uses it to find the
    credentials that expire soon, and those that can be deleted because nobody uses them. The value of a credential is
    never included.

    ``credentials`` is sorted by status, then by owner, name and kind. ``expiringWithinDays`` and ``idleAfterDays``
    are the numbers of days that decide whether a credential is ``expiring`` or ``idle``.
    """

    scope: UsageScope
    expiring_within_days: int = Field(..., description="How soon a credential that is expiring expires.")
    idle_after_days: int = Field(..., description="How long ago an idle credential was last used.")
    totals: CredentialTotals
    credentials: list[CredentialRow]


###############################################################################
# Latency
###############################################################################
LatencyKind = Literal["prompts", "commands"]
"""
Which requests a latency report covers: ``prompts``, which wait for an LLM, or ``commands``, which are all others.

A report never combines them. A prompt takes seconds and a command milliseconds, so a percentile of both would
describe neither.
"""

MAX_SLOWEST_REQUESTS = 20
"""The largest number of requests in a latency report's list of the slowest."""


class LatencyTimes(UsageReportModel):
    """
    How long a set of requests took: the median, and the times within which 95% and 99% of them were answered.

    The latency report uses these fields for all of its requests, and for those of each period, resource, command and
    LLM. Only the requests that succeeded and have a known time count, which are ``requests`` minus ``errors`` minus
    ``untimed``. A refused request is answered at once, so including it would make a failing service look fast.

    **Fields**

    - ``requests``: every request, including those that failed.
    - ``errors``: the requests with an HTTP status of 400 or more.
    - ``untimed``: the requests that succeeded but whose time isn't known, such as those from before times were
      recorded.
    - ``medianMs``, ``p95Ms`` and ``p99Ms``: in milliseconds, or null if there is no time to report. Each is the time
      of an actual request (the nearest-rank method), and not an average of two.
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
    """
    How long the requests of one day, week, month or year took.

    The ``periods`` of a ``LatencyReport`` are these, one for each period of the range, including those without
    requests. ``start`` is the period's first day. A week starts on Monday.
    """

    start: date = Field(..., description="The period's first day. A week starts on Monday.")


class LatencyResource(LatencyTimes):
    """
    How long the requests to one resource took, such as an LLMClient or a Proxy.

    The ``resources`` of a ``LatencyReport`` are these, the slowest first.

    **Fields**

    - ``kind``: the kind of resource, in lower case, e.g. ``llmclient``. It is empty in the row for the requests that
      name no resource.
    - ``resourceId`` and ``name``: the resource. The id is null and the name is empty if it was deleted.
    """

    kind: str = Field(..., description="The resource's kind, e.g. llmclient, or empty for requests that name none.")
    resource_id: Optional[int] = Field(..., description="Its id, or null for a deleted one.")
    name: str = Field(..., description="Its name, or empty for a deleted one.")


class LatencyCommand(LatencyTimes):
    """
    How long one command took for one kind of resource, such as applying a Guardrail.

    The ``commands`` of a ``LatencyReport`` are these, the slowest first. ``command`` is e.g. ``apply``, and ``thing``
    the kind of resource, e.g. ``Guardrail``. A report of prompts has none.
    """

    thing: str = Field(..., description="The kind of resource, e.g. Guardrail.")
    command: str = Field(..., description="The command, e.g. apply.")


class LatencyModel(LatencyTimes):
    """
    How long the prompts took that one LLM answered, including the time that Smarter itself needed.

    The ``models`` of a ``LatencyReport`` are these, the slowest first. A report of commands has none. A prompt can
    call several LLMs, in which case it counts only for the first.

    **Fields**

    - ``model``: the name of the LLM. It is empty in the row for the prompts that weren't charged to any, such as
      those that were refused.
    - ``provider``: the name of the Provider that answered, or empty if it isn't known.
    """

    model: str = Field(..., description="The LLM, or empty if none was charged for, e.g. a prompt that was refused.")
    provider: str = Field(..., description="The name of the Provider that answered, or empty if it isn't known.")


class SlowRequest(UsageReportModel):
    """
    One of the slowest requests of a latency report: what was requested, by whom, and how long it took.

    The ``slowest`` list of a ``LatencyReport`` has at most 20, including requests that failed. It never contains what
    the user or an LLM wrote.

    **Fields**

    - ``key``: identifies the request's entry in the Smarter Journal.
    - ``createdAt``: when the request was answered. ``durationMs``: how long that took, in milliseconds.
    - ``command`` and ``thing``: what was done, and to which kind of resource, e.g. ``prompt`` and ``LLMClient``.
    - ``resourceKind`` and ``resourceName``: the resource, or empty if it isn't known.
    - ``model``: the LLM that answered, or empty if none did.
    - ``username``: who sent it, or empty if nobody was signed in.
    """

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
    """
    How long requests took in a range of days: by period, by resource, by command and by LLM, with the slowest ones.

    It is the response of ``GET /api/web/account/reports/latency/``. It covers either the prompts, which wait for an
    LLM, or the other commands, as ``kind`` says. A prompt takes seconds and a command milliseconds, so the two are
    never combined. The report has the requests that the signed-in user may see, according to its ``scope``.

    **Fields**

    - ``earliest``: the first day that a range can include. Older requests have been deleted.
    - ``journalEnabled``: whether requests are being recorded. While they aren't, nothing new is counted.
    - ``totals``: the times of all requests of the range.
    - ``periods``: the times by day, week, month or year, as ``granularity`` says, the oldest first.
    - ``resources``, ``commands`` and ``models``: the times by resource, by command and by LLM. Each list is sorted by
      the 95th percentile, the slowest first. ``commands`` is empty for prompts, and ``models`` for commands.
    - ``slowest``: the slowest single requests.
    """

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
    """
    The query string of the latency report, ``GET /api/web/account/reports/latency/``.

    ``kind`` is ``prompts`` or ``commands``. ``granularity`` is the length of a period: ``day``, ``week``, ``month``
    or ``year``. Without a ``start``, the report covers 30 days, 12 weeks, 12 months or 5 years, and without an
    ``end``, it ends today, in UTC.
    """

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
"""The requests that the errors report covers: ``all``, ``prompts`` (which wait for an LLM) or ``commands``."""

ErrorGroup = Literal["sign_in", "limits", "rejected", "server"]
"""
Why a request failed, derived from its HTTP status.

- ``sign_in``: the caller isn't signed in, or isn't allowed to do it (401 and 403).
- ``limits``: a budget is spent, or there were too many requests (402 and 429).
- ``rejected``: any other 4xx, such as an invalid manifest or a resource that doesn't exist.
- ``server``: 500 or more, a failure of Smarter or of an LLM provider.
"""

FAILED_REQUESTS_PAGE_SIZE = 50
"""The number of failed requests on a page, if the query doesn't say otherwise."""

MAX_FAILED_REQUESTS_PAGE_SIZE = 200
"""The largest number of failed requests that a query may request for a page."""


class ErrorCounts(UsageReportModel):
    """
    A set of requests, and how many of them failed, by reason.

    The errors report uses these fields for all of its requests, and for those of each period, command, user and
    account. ``requests`` is all of them, failed or not. ``errors`` is those with an HTTP status of 400 or more, and
    is the sum of the other four:

    - ``signIn``: the caller wasn't signed in, or wasn't allowed to do it (401 and 403).
    - ``limits``: a budget was spent, or there were too many requests (402 and 429).
    - ``rejected``: any other 4xx, such as an invalid manifest or a resource that doesn't exist.
    - ``server``: 500 or more, a failure of Smarter or of an LLM provider.
    """

    requests: int = Field(default=0, description="Every request, failed or not.")
    errors: int = Field(default=0, description="Those that failed, with an HTTP status of 400 or more.")
    sign_in: int = Field(default=0, description="401 and 403: not signed in, or not allowed.")
    limits: int = Field(default=0, description="402 and 429: a spent budget, or too many requests.")
    rejected: int = Field(default=0, description="Any other 4xx, e.g. an invalid manifest.")
    server: int = Field(default=0, description="500 or more: Smarter failed, or an LLM provider did.")


class ErrorPeriod(ErrorCounts):
    """
    How many requests failed on one day, or in one week, month or year.

    The ``periods`` of an ``ErrorsReport`` are these, one for each period of the range, including those without
    requests. ``start`` is the period's first day. A week starts on Monday.
    """

    start: date = Field(..., description="The period's first day. A week starts on Monday.")


class ErrorStatusCount(UsageReportModel):
    """
    How many requests of a command failed with one HTTP status, such as 404.

    An ``ErrorCommand`` has one for each status that occurred, the most frequent first. It shows what a count like
    ``rejected`` consists of.
    """

    status_code: int
    errors: int


class ErrorCommand(ErrorCounts):
    """
    How many requests of one command failed, such as applying a Guardrail.

    The ``commands`` of an ``ErrorsReport`` are these, the most errors first. A command without errors isn't in the
    list. ``command`` is e.g. ``apply``, and ``thing`` the kind of resource, e.g. ``Guardrail``. Both can be empty.
    ``statuses`` divides the errors by HTTP status.
    """

    thing: str = Field(..., description="The kind of resource, e.g. Guardrail, or empty.")
    command: str = Field(..., description="The command, e.g. apply, or empty.")
    statuses: list[ErrorStatusCount] = Field(..., description="Its errors by HTTP status, the most first.")


class ErrorUser(ErrorCounts):
    """
    How many requests of one user failed.

    The ``users`` of an ``ErrorsReport`` are these, the most errors first. A user without errors isn't in the list. In
    a superuser's report, one row can be for the requests that nobody was signed in for: its ``userProfileId`` is null
    and its ``username`` is empty.
    """

    user_profile_id: Optional[int] = Field(..., description="The user's profile id, or null if nobody signed in.")
    username: str = Field(..., description="The user's name, or empty if nobody signed in.")


class ErrorAccount(ErrorCounts):
    """
    How many requests of the users of one account failed.

    The ``accounts`` of an ``ErrorsReport`` are these, the most errors first. Only a superuser gets them, and an
    account without errors isn't in the list. ``users`` is how many of the account's users had a request that failed.
    In the row for the requests that nobody was signed in for, ``accountId`` is null.
    """

    account_id: Optional[int] = Field(..., description="The account's id, or null if nobody signed in.")
    account_number: str
    company_name: str
    users: int = Field(..., description="How many of its users had a request that failed.")


class ErrorsReport(UsageReportModel):
    """
    How many requests failed in a range of days, and why: by period, by command, by user and by account.

    It is the response of ``GET /api/web/account/reports/errors/``. ``FailedRequestsPage`` has the same requests one
    by one. The report has the requests that the signed-in user may see, according to its ``scope``.

    ``commands``, ``users`` and ``accounts`` have only rows with at least one error, the most errors first. Their
    ``errors`` therefore add up to those of the ``totals``, but their ``requests`` don't.

    **Fields**

    - ``kind``: which requests the report covers: ``all``, ``prompts``, which wait for an LLM, or ``commands``, which
      are the others.
    - ``earliest``: the first day that a range can include. Older requests have been deleted.
    - ``journalEnabled``: whether requests are being recorded. While they aren't, nothing new is counted.
    - ``periods``: each day, week, month or year of the range, as ``granularity`` says, the oldest first.
    - ``users``: for a superuser, with a row for the requests that nobody was signed in for.
    - ``accounts``: always empty for anyone but a superuser.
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
    """
    The query string of the errors report, ``GET /api/web/account/reports/errors/``.

    ``kind`` is ``all``, ``prompts`` or ``commands``. ``granularity`` is the length of a period: ``day``, ``week``,
    ``month`` or ``year``. Without a ``start``, the report covers 30 days, 12 weeks, 12 months or 5 years, and without
    an ``end``, it ends today, in UTC.
    """

    kind: ErrorsKind = "all"
    granularity: Granularity = "day"
    start: Optional[date] = Field(
        default=None, description="The first day. 30 days, 12 weeks, 12 months or 5 years by default."
    )
    end: Optional[date] = Field(default=None, description="The last day. Today, in UTC, by default.")


class FailedRequest(UsageReportModel):
    """
    A request that failed: what was requested, by whom, and what the caller was told.

    The ``requests`` of a ``FailedRequestsPage`` are these. It never contains a stack trace.

    **Fields**

    - ``key``: identifies the request's entry in the Smarter Journal.
    - ``createdAt``: when the request was answered.
    - ``userProfileId`` and ``username``: who sent it. The id is null and the name is empty if nobody was signed in.
    - ``command`` and ``thing``: what was done, and to which kind of resource, e.g. ``apply`` and ``Guardrail``.
    - ``resourceKind`` and ``resourceName``: the resource, or empty if it isn't known.
    - ``statusCode``: the HTTP status of the response, 400 or more.
    - ``errorClass``: the type of error, e.g. ``SAMBrokerErrorNotFound`` or a type that an LLM provider has defined.
      It can be empty.
    - ``message``: what the caller was told, shortened, or empty. It can quote what the caller sent, so treat it as
      private.
    """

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
    """
    One page of the requests that failed, the newest first.

    It is the response of ``GET /api/web/account/reports/failed-requests/``. The errors report counts the failures,
    and this one lists them. It has the requests that the signed-in user may see, according to its ``scope``.

    To get the next page, send the same query again with ``nextCursor`` as its ``before``. ``nextCursor`` is null on
    the last page.
    """

    scope: UsageScope
    requests: list[FailedRequest]
    next_cursor: Optional[str] = Field(..., description="The next page's before, or null on the last page.")


class FailedRequestsQuery(UsageReportModel):
    """
    The query string of the list of failed requests, ``GET /api/web/account/reports/failed-requests/``.

    **Fields**

    - ``kind``: ``all``, ``prompts``, which wait for an LLM, or ``commands``, which are the others.
    - ``group``: only the requests that failed for one reason: ``sign_in`` (401 and 403), ``limits`` (402 and 429),
      ``rejected`` (any other 4xx) or ``server`` (500 or more).
    - ``start`` and ``end``: the range of days. The default is the last 30 days, up to today, in UTC.
    - ``before``: the ``nextCursor`` of the previous page. Without it, the page has the newest requests.
    - ``limit``: the number of requests on the page: 50 by default, and at most 200.
    """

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
"""
The responses of the reports' api.

:func:`contract_schema` describes them as they are sent.

The models that they contain are included with them.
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
"""The query strings of the reports' api.

:func:`contract_schema` describes them as they are accepted.
"""


def contract_schema() -> SmarterDictType:
    """
    Return the JSON Schema of the contract, in the 2020-12 draft.

    ``manage.py export_account_reports_schema`` writes it to :data:`SCHEMA_PATH`.

    :returns: The schema, whose ``$defs`` have one definition for each model.
    """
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
    """
    Return the JSON Schema of the contract as text, exactly as it is saved in ``account-reports.schema.json``.

    :returns: The schema, indented, with sorted keys and a newline at the end.
    """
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
