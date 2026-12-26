"""
Budgets: spending limits that Smarter enforces on users, accounts, LLMClients and other resources.

A budget keeps an LLMClient, a student or a whole department from spending more than intended. An operator defines it
once, and attaches it to as many resources as it should limit.

**What it provides**

- :class:`Budget`: the limits themselves, e.g. $10 per month. It isn't tied to any resource.
- :class:`ResourceConstraint`: a budget attached to one resource. It compares the resource's spending to the limits.
- :class:`ResourceLock`: created when a limit is reached. While it exists, charges to the resource are refused.
- :func:`charge_authorization`: the check that every feature makes before it spends.
- :func:`evaluate_budgets`: the hourly evaluation, which Celery Beat runs.

**How it works**

A university allows each student $10 per month::

    budget = Budget.objects.create(
        name="student_monthly_allowance",
        period=BudgetPeriod.MONTH,
        periodic_limit=Decimal("10.00"),
        message="You have used this month's AI allowance. It renews on the 1st.",
    )
    budget.attach(user_profile)

1. Before each of the student's prompts, the harness calls :func:`charge_authorization`, which finds no lock.
2. The LLM answers, and a Celery task creates a charge for the student's UserProfile. The charge's signal calls
   :func:`evaluate_resource_constraints`.
3. At $8, which is the default warning threshold of 80%, the ``budget_warning`` signal is sent.
4. At $10, :meth:`ResourceConstraint.evaluate` creates a lock, and ``budget_exceeded`` is sent. The student's next
   prompt raises :class:`SmarterBudgetExceededError`, and the chat window shows the budget's message.
5. When the month ends, the lock expires, and the hourly evaluation removes it.

**Rules**

- A budget can be attached to anything that has a record locator, e.g. a UserProfile, an Account, an LLMClient, a
  Provider, a Proxy or an API key. A budget that is attached to a User is attached to each of their UserProfiles.
- One request is charged to every resource that took part in it, so each one's budget counts it.
- Spending is known only after a call ends. A resource can therefore exceed a limit by the cost of the calls that were
  running when it was reached.
- A lock ends when the billing period or the budget's duration ends, the budget is raised, or the budget is detached or
  deactivated.

**Security**

A Budget has no owner. Only superusers create, change and attach budgets with a manifest. :func:`is_visible` decides who
may read the budgets of a resource.
"""

from calendar import monthrange
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Optional, Union

from cache_results import cache_results
from django.contrib.auth.models import User
from django.db import models
from django.db.models import Q
from django.utils import timezone

from smarter.apps.core.account.signals import (
    budget_exceeded,
    budget_released,
    budget_warning,
    charge_authorized,
    charge_declined,
)
from smarter.apps.core.platform.models import MetaDataModel
from smarter.common.exceptions import SmarterException, SmarterValueError
from smarter.lib import logging
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.record_locator import models_by_record_locator_prefix
from smarter.lib.typing import SmarterDictType

from .account import Account
from .charge import Actuals, get_actuals
from .user_profile import UserProfile

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])

LOCK_CACHE_TIMEOUT = 60  # seconds. Locks also invalidate it when they are created or removed.


class SmarterChargeAuthorizationError(SmarterException):
    """
    Raised when Smarter refuses a charge before it is made.

    It is the base class of :class:`SmarterBudgetExceededError`, which is the only reason that
    :func:`charge_authorization` has to refuse one. Catch this class to handle any later reason as well, as the Proxy
    does.
    """


class SmarterBudgetExceededError(SmarterChargeAuthorizationError):
    """
    Raised when a budget's lock forbids charges to a resource.

    :func:`charge_authorization` raises it before any spending, so the request made no charge. The caller ends the
    request and shows the error's message to the person who made it, e.g. in the chat window: the message is the
    budget's own ``message``, or else a description of the limit that was reached.

    :param message: The text to show.
    :param resource_locator: The record locator of the locked resource, e.g. ``llmclient-rc2x``. It isn't part of the
        message.
    """

    def __init__(self, message: str = "", resource_locator: Optional[str] = None):
        self.resource_locator = resource_locator
        super().__init__(message)


class BudgetPeriod(models.TextChoices):
    """
    The length of a budget's billing period: an hour, a day, a week or a month.

    An operator chooses one as the ``period`` of a budget. The budget's periodic limit applies to the spending in each
    period, and its duration is a number of these periods.

    Periods follow the calendar of the platform's time zone, not the date on which the budget was attached. A day begins
    at midnight, a week on Monday, and a month on the 1st. A monthly budget that is attached on the 31st therefore
    starts again the next day.
    """

    HOUR = "hour", "Hour"
    DAY = "day", "Day"
    WEEK = "week", "Week"
    MONTH = "month", "Month"


BUDGET_PERIOD_ADJECTIVES: dict[str, str] = {
    BudgetPeriod.HOUR: "hourly",
    BudgetPeriod.DAY: "daily",
    BudgetPeriod.WEEK: "weekly",
    BudgetPeriod.MONTH: "monthly",
}
"""Each :class:`BudgetPeriod` as an adjective, for the reason that a lock gives, e.g. "the daily limit of $10.00"."""


class BudgetUnit(models.TextChoices):
    """
    What a budget's limits count.

    - ``cost``: US dollars. A model without a price costs nothing, so a budget in this unit doesn't limit it. See
      :class:`~smarter.apps.core.account.models.LLMPrices`.
    - ``tokens``: the total of prompt and completion tokens, whatever the model. Compute time has a cost but no tokens,
      so a budget in this unit doesn't limit it.
    """

    COST = "cost", "Cost (USD)"
    TOKENS = "tokens", "Tokens"


class BudgetAction(models.TextChoices):
    """
    What Smarter does when a resource's spending reaches a limit of its budget.

    - ``block``: lock the resource, so that further charges are refused until the lock ends. This is the default.
    - ``warn``: only send the ``budget_exceeded`` signal, once per billing period. The resource keeps working, which
      suits an operator who wants to observe a budget before enforcing it.
    """

    BLOCK = "block", "Block further charges"
    WARN = "warn", "Warn only"


def period_start(period: str, when: datetime) -> datetime:
    """
    Return the beginning of the billing period that contains a time.

    Periods follow the calendar of ``settings.TIME_ZONE``. A week begins on Monday.

    :param period: A :class:`BudgetPeriod`: hour, day, week or month.
    :param when: A time in the period.
    :returns: The beginning of the period.
    :raises SmarterValueError: If the period is unknown.
    """
    when = timezone.localtime(when).replace(minute=0, second=0, microsecond=0)
    if period == BudgetPeriod.HOUR:
        return when
    when = when.replace(hour=0)
    if period == BudgetPeriod.DAY:
        return when
    if period == BudgetPeriod.WEEK:
        return when - timedelta(days=when.weekday())
    if period == BudgetPeriod.MONTH:
        return when.replace(day=1)
    raise SmarterValueError(f"Unknown budget period: {period}")


def add_periods(period: str, start: datetime, periods: int) -> datetime:
    """
    Return the time that is a number of billing periods after another.

    A month keeps the day of ``start``, or the last day of a month that is too short to have it.

    :param period: A :class:`BudgetPeriod`: hour, day, week or month.
    :param start: The time to count from, usually the beginning of a period.
    :param periods: The number of periods to add. A negative number goes back.
    :returns: The later time.
    :raises SmarterValueError: If the period is unknown.
    """
    if period == BudgetPeriod.HOUR:
        return start + timedelta(hours=periods)
    if period == BudgetPeriod.DAY:
        return start + timedelta(days=periods)
    if period == BudgetPeriod.WEEK:
        return start + timedelta(weeks=periods)
    if period == BudgetPeriod.MONTH:
        months = start.year * 12 + start.month - 1 + periods
        year, month = divmod(months, 12)
        return start.replace(year=year, month=month + 1, day=min(start.day, monthrange(year, month + 1)[1]))
    raise SmarterValueError(f"Unknown budget period: {period}")


def resource_locators_for(resource: Union[str, User, TimestampedModel]) -> list[str]:
    """
    Return the record locators that a budget is attached to for a resource.

    A User has none of their own. Their charges are created for their UserProfiles, one per account that they belong to,
    so a budget for a User is attached to each of those.

    :param resource: The resource, or its record locator.
    :returns: The record locators. The list is empty for a User without a UserProfile.
    :raises SmarterValueError: If a budget can't be attached to an object of this type.
    """
    if isinstance(resource, str):
        return [resource]
    if isinstance(resource, User):
        # pylint: disable=C0415
        from .user_profile import UserProfile

        return [user_profile.record_locator for user_profile in UserProfile.objects.filter(user=resource)]
    if isinstance(resource, TimestampedModel):
        return [resource.record_locator]
    raise SmarterValueError(f"A budget cannot be attached to {type(resource).__name__}.")


def resolve_resource(resource_locator: str) -> Optional[TimestampedModel]:
    """
    Return the resource that has a record locator, e.g. ``llmclient-rc2x``, or None.

    The model is found by the locator's prefix, in
    :func:`~smarter.lib.manifest.record_locator.models_by_record_locator_prefix`, which is built once per process.

    :param resource_locator: The record locator.
    :returns: The instance, or None if no TimestampedModel has the prefix, or the row doesn't exist.
    """
    prefix = resource_locator.split("-", 1)[0]
    model = models_by_record_locator_prefix().get(prefix)
    if model is None:
        return None
    if not issubclass(model, TimestampedModel):
        return None
    instance = model.get_object_by_locator(resource_locator)
    return instance


RESOURCE_MODELS = {
    "ApiConnection": "connection.ApiConnection",
    "SqlConnection": "connection.SqlConnection",
    "LLMClient": "llmclient.LLMClient",
    "LLMHost": "llmhost.LLMHost",
    "LLMHostCompute": "llmhost.LLMHostCompute",
    "MCPClient": "mcpclient.MCPClient",
    "Orchestrator": "orchestrator.Orchestrator",
    "Provider": "provider.Provider",
    "Proxy": "proxy.Proxy",
    "Vectorsearch": "vectorsearch.Vectorsearch",
    "ApiPlugin": "llmtool.PluginMeta",
    "SkillPlugin": "llmtool.PluginMeta",
    "SqlPlugin": "llmtool.PluginMeta",
    "Plugin": "llmtool.PluginMeta",
    # another spelling of Plugin, which budgets' manifests may still use.
    "StaticPlugin": "llmtool.PluginMeta",
    "WebsearchPlugin": "llmtool.PluginMeta",
    "ImageSearchPlugin": "llmtool.PluginMeta",
    "FileLibraryPlugin": "llmtool.PluginMeta",
    "SmarterAuthToken": "drf.SmarterAuthToken",
}
"""
The Django model of each kind of resource that a user owns, and that a Budget's manifest can name.

The keys are the kinds, and the values are model labels. Account and User aren't here, because no user owns them.
"""


def resource_to_manifest(resource_locator: str) -> SmarterDictType:
    """
    Describe a resource as an entry of a Budget manifest's ``spec.resources``, which the Budget list shows too.

    :param resource_locator: The resource's record locator, e.g. ``llmclient-rc2x``.
    :returns: The resource's kind and name, and its owner's account number if it has one. A resource that no longer
        exists, or whose kind isn't in :data:`RESOURCE_MODELS`, is described by its ``recordLocator``.
    """
    resource = resolve_resource(resource_locator)
    if isinstance(resource, Account):
        return {"kind": "Account", "name": resource.account_number}
    if isinstance(resource, UserProfile):
        return {
            "kind": "User",
            "name": resource.user.username,
            "accountNumber": resource.account.account_number,
        }
    if resource is not None and isinstance(getattr(resource, "user_profile", None), UserProfile):
        model_label = resource._meta.label  # pylint: disable=protected-access
        kind = getattr(resource, "kind", None) if model_label == "llmtool.PluginMeta" else None
        kind = str(kind) if kind else next((k for k, label in RESOURCE_MODELS.items() if label == model_label), None)
        if kind:
            return {
                "kind": kind,
                "name": resource.name,  # type: ignore[attr-defined]
                "accountNumber": resource.user_profile.account.account_number,  # type: ignore[attr-defined]
            }
    return {"recordLocator": resource_locator}


# pylint: disable=too-many-return-statements
def is_visible(user_profile: "UserProfile", resource_locator: str) -> bool:
    """
    Return whether a user may see the budgets attached to a resource.

    - A superuser may see every budget.
    - Any user may see those of their own UserProfile, and of the resources that they own.
    - A staff user may also see those of their account, its UserProfiles, and the resources of its members.

    :param user_profile: The user's UserProfile.
    :param resource_locator: The record locator of the resource.
    :returns: True if the user may see them.
    """
    user = user_profile.user
    if user.is_superuser:
        return True
    if resource_locator == user_profile.record_locator:
        return True
    if resource_locator == user_profile.account.record_locator:
        return user.is_staff
    resource = resolve_resource(resource_locator)
    # pylint: disable=C0415,W0621
    from .user_profile import UserProfile

    if isinstance(resource, UserProfile):
        return user.is_staff and resource.account_id == user_profile.account_id  # type: ignore[attr-defined]
    owner = getattr(resource, "user_profile", None)
    if isinstance(owner, UserProfile):
        if owner.pk == user_profile.pk:
            return True
        return user.is_staff and owner.account_id == user_profile.account_id  # type: ignore[attr-defined]
    return False


class Budget(MetaDataModel):
    """
    A spending limit that is defined once, and can then be applied to any number of people and resources.

    LLM providers charge for every token, so an unlimited user or a badly written application can run up a large bill.
    A Budget states how much may be spent, over what time, and what happens when the money runs out. In practice, a
    budget might be:

    - an allowance of $10 per month for each student of a class section, and at most $100 for the whole course;
    - $10,000 for the life of a client's project, without a monthly limit;
    - a rate limit of 50,000 tokens per hour for a user, to slow down heavy use;
    - $500 per month for the servers that run a self-hosted LLM.

    **A Budget is a policy, not a pot of money**

    A Budget limits nothing by itself. :meth:`attach` applies it to one resource, such as a UserProfile, an LLMClient
    or an API key, and creates a :class:`ResourceConstraint`. Each resource is then measured separately: thirty
    students who have the same $10 budget may spend $10 each, and one who runs out doesn't affect the others.

    When a resource reaches a limit, a :class:`ResourceLock` refuses its next charge until the limit no longer
    applies. The spending itself is recorded in :class:`~smarter.apps.core.account.models.Charge`.

    A superuser creates a Budget by applying a manifest of kind ``Budget``, or in the Django admin.

    **Fields**

    - ``name``: a unique name in snake_case, by which manifests refer to the budget.
    - ``unit``: a :class:`BudgetUnit`, which says whether the limits are US dollars or tokens.
    - ``period`` and ``periodic_limit``: the most that a resource may spend in each billing period.
    - ``absolute_limit``: the most that a resource may spend in total, from when the budget is attached to it.
    - ``duration``: the number of billing periods, from the one in which the budget is attached, after which it no
      longer applies.
    - ``action``: a :class:`BudgetAction`, which says whether reaching a limit locks the resource or only sends a
      signal.
    - ``warning_threshold``: the percentage of a limit at which ``budget_warning`` is sent.
    - ``message``: what people are told when the budget refuses their request. When it is empty, they are told which
      limit was reached.

    A limit or a duration of 0 means that there is none, not that nothing may be spent. A threshold of 0 turns the
    warning off.

    A change to a budget applies at once to every resource that it is attached to, because saving it evaluates them all.
    """

    name = models.CharField(
        max_length=255,
        unique=True,
        help_text="The budget's name, in snake_case. Unique: manifests refer to budgets by name.",
        validators=[SmarterValidator.validate_snake_case, SmarterValidator.validate_no_spaces],
    )
    period = models.CharField(
        max_length=10,
        choices=BudgetPeriod,
        default=BudgetPeriod.MONTH,
        help_text="The billing period of the periodic limit, and of the duration.",
    )
    unit = models.CharField(
        max_length=10,
        choices=BudgetUnit,
        default=BudgetUnit.COST,
        help_text="What the limits measure: cost in USD, or total tokens.",
    )
    duration = models.PositiveIntegerField(
        default=0,
        help_text="The duration of the budget in billing periods, from when it is attached. Afterwards, the budget no longer applies. 0 means no limit.",
    )
    periodic_limit = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal("0.00"),
        help_text="The maximum cost or tokens that can be incurred in a billing period. 0 means no limit.",
    )
    absolute_limit = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal("0.00"),
        help_text="The maximum cost or tokens that can be incurred in total, from when it is attached. 0 means no limit.",
    )
    action = models.CharField(
        max_length=10,
        choices=BudgetAction,
        default=BudgetAction.BLOCK,
        help_text="What happens when a limit is reached: block further charges, or only send the budget_exceeded signal.",
    )
    warning_threshold = models.PositiveSmallIntegerField(
        default=80,
        help_text="The percentage of a limit at which the budget_warning signal is sent, once per billing period. 0 means never.",
    )
    message = models.TextField(
        blank=True,
        default="",
        help_text="What people are told when this budget blocks their request, e.g. in the chat window. Empty means a description of the limit that was reached.",
    )

    def __str__(self) -> str:
        return str(self.name)

    def is_readable_by(self, user) -> bool:
        """
        Return whether a user may read this budget.

        A superuser may read every budget. Any other user may read one that is attached to a resource whose budgets they
        may see, as :func:`is_visible` decides for their selected UserProfile.

        A Budget has no owner, so :func:`smarter.apps.backoffice.console.resource_detail.readable_instance` calls this
        method instead of comparing owners.

        :param user: The user.
        :returns: True if they may read it.
        """
        # pylint: disable=import-outside-toplevel
        from .user_profile import UserProfile

        if not getattr(user, "is_authenticated", False):
            return False
        if user.is_superuser:
            return True
        try:
            user_profile = UserProfile.get_cached_object(user=user)
        except UserProfile.DoesNotExist:
            return False
        locators = self.constraints.values_list("resource_locator", flat=True)  # type: ignore[attr-defined]
        for locator in locators:
            if is_visible(user_profile, locator):
                return True
        return False

    def validate(self):
        """
        Check that the limits aren't negative, and that the warning threshold is at most 100.

        :raises SmarterValueError: If a value is invalid.
        """
        super().validate()
        if self.periodic_limit < 0 or self.absolute_limit < 0:
            raise SmarterValueError("Budget limits cannot be negative.")
        if self.warning_threshold > 100:
            raise SmarterValueError("Budget warning_threshold is a percentage, from 0 to 100.")

    def format_amount(self, amount: Union[Decimal, int]) -> str:
        """
        Return an amount as text in this budget's unit, e.g. ``$10.00`` or ``50,000 tokens``.

        :param amount: The amount, in US dollars or tokens.
        :returns: The text.
        """
        if self.unit == BudgetUnit.TOKENS:
            return f"{int(amount):,} tokens"
        return f"${Decimal(amount):,.2f}"

    def attach(
        self, resource: Union[str, User, TimestampedModel], start_date: Optional[datetime] = None
    ) -> list["ResourceConstraint"]:
        """
        Enforce this budget on a resource.

        The resource's existing spending is evaluated at once, so with an early ``start_date`` the resource can be
        locked immediately. Attaching the budget again reactivates it, and keeps the first start date.

        :param resource: The resource, or its record locator. A User stands for each of their UserProfiles.
        :param start_date: The time from which charges count. Defaults to now.
        :returns: The resource constraints, one per record locator.
        :raises SmarterValueError: If a budget can't be attached to an object of this type.
        """
        retval = []
        for resource_locator in resource_locators_for(resource):
            constraint, created = ResourceConstraint.objects.get_or_create(
                budget=self,
                resource_locator=resource_locator,
                defaults={"start_date": start_date or timezone.now()},
            )
            if not created and not constraint.is_active:
                constraint.is_active = True
                constraint.save()
            retval.append(constraint)
        return retval

    def detach(self, resource: Union[str, User, TimestampedModel]) -> int:
        """
        Stop enforcing this budget on a resource, and delete its locks.

        :param resource: The resource, or its record locator. A User stands for each of their UserProfiles.
        :returns: The number of resource constraints that were deleted.
        :raises SmarterValueError: If a budget can't be attached to an object of this type.
        """
        constraints = ResourceConstraint.objects.filter(
            budget=self, resource_locator__in=resource_locators_for(resource)
        )
        retval = constraints.count()
        constraints.delete()
        return retval


class ResourceConstraint(TimestampedModel):
    """
    One budget as it applies to one resource: the allowance of a particular student, LLMClient or API key.

    A :class:`Budget` is a policy, e.g. "$10 per month". A ResourceConstraint is that policy applied to somebody or
    something: "Ana may spend $10 per month, starting on September 1, and was warned on the 24th". A class of thirty
    students who share a budget therefore has one Budget and thirty ResourceConstraints, and each of them records its
    own dates and warnings.

    A resource can have several constraints at the same time, such as an hourly limit on tokens and a monthly limit on
    cost. Each is enforced separately, and any of them can lock the resource.

    :meth:`Budget.attach` creates the constraint, once per budget and resource. The constraint is evaluated when it is
    saved, when its budget is saved, when a charge to the resource is created, and every hour.

    **Fields**

    - ``budget``: the :class:`Budget`.
    - ``resource_locator``: the record locator of the resource, e.g. ``llmclient-rc2x``. It is text rather than a
      foreign key, because the resource can be of any model. It is not this row's own ``record_locator``.
    - ``is_active``: whether the budget is enforced. When it is False, the lock is removed.
    - ``start_date``: when the budget began to apply. Earlier charges don't count, even in the first billing period.
    - ``warned_at`` and ``exceeded_at``: when ``budget_warning`` and ``budget_exceeded`` were last sent, so that neither
      is repeated in the same billing period.

    **Methods to start with**

    - :meth:`evaluate` compares the spending to the limits, and locks or unlocks the resource.
    - :meth:`status` returns the budget, the spending and the lock as a dict, for the console and the API.
    - :meth:`series` returns the spending of the last billing periods, for a chart.

    Most methods take ``now``, which defaults to the current time.
    """

    # pylint: disable=C0115
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["budget", "resource_locator"], name="account_resourceconstraint_unique"),
        ]

    budget = models.ForeignKey(
        Budget,
        on_delete=models.CASCADE,
        null=True,
        related_name="constraints",
        help_text="The budget that is enforced on the resource.",
    )
    resource_locator = models.CharField(
        max_length=255,
        db_index=True,
        help_text="The TimestampedModel.resource_locator of the resource that this constraint is associated with.",
    )
    is_active = models.BooleanField(default=True, help_text="Whether the budget is enforced.")
    start_date = models.DateTimeField(
        default=timezone.now,
        help_text="When the budget began to apply to the resource. The duration and the absolute limit count from here.",
    )
    warned_at = models.DateTimeField(
        null=True, blank=True, help_text="When the budget_warning signal was last sent for this resource."
    )
    exceeded_at = models.DateTimeField(
        null=True, blank=True, help_text="When the budget_exceeded signal was last sent for this resource."
    )

    def __str__(self) -> str:
        return f"{self.budget} -> {self.resource_locator}"

    def validate(self):
        """
        Check that the constraint has a budget and a resource locator.

        :raises SmarterValueError: If either is missing.
        """
        super().validate()
        if self.budget_id is None:  # type: ignore[attr-defined]
            raise SmarterValueError("A resource constraint requires a budget.")
        if not self.resource_locator:
            raise SmarterValueError("A resource constraint requires a resource_locator.")

    # -------------------------------------------------------------------------
    # budget vs actual
    # -------------------------------------------------------------------------
    @property
    def expires_at(self) -> Optional[datetime]:
        """
        Return when the budget's duration ends for this resource.

        The duration counts whole billing periods, from the beginning of the period that contains the start date.

        :returns: The time, or None if the budget has no duration.
        """
        if not self.budget.duration:  # type: ignore[union-attr]
            return None
        period = self.budget.period  # type: ignore[union-attr]
        return add_periods(period, period_start(period, self.start_date), self.budget.duration)  # type: ignore[union-attr]

    def is_expired(self, now: Optional[datetime] = None) -> bool:
        """
        Return whether the budget's duration has ended, after which the budget no longer applies.

        :param now: The time to check. Defaults to now.
        :returns: False if the budget has no duration.
        """
        expires_at = self.expires_at
        return expires_at is not None and (now or timezone.now()) >= expires_at

    def current_period(self, now: Optional[datetime] = None) -> tuple[datetime, datetime]:
        """
        Return the beginning and the end of a billing period.

        :param now: A time in the period. Defaults to now.
        :returns: The beginning, and the end, which is the beginning of the next period.
        """
        start = period_start(self.budget.period, now or timezone.now())  # type: ignore[union-attr]
        return start, add_periods(self.budget.period, start, 1)  # type: ignore[union-attr]

    def measure(self, actuals: Actuals) -> Decimal:
        """
        Return some spending in the budget's unit.

        :param actuals: The spending.
        :returns: The tokens, or the cost in USD.
        """
        if self.budget.unit == BudgetUnit.TOKENS:  # type: ignore[union-attr]
            return Decimal(actuals.total_tokens)
        return actuals.total_cost

    def periodic_actual(self, now: Optional[datetime] = None) -> Decimal:
        """
        Return the resource's spending in a billing period, up to a time.

        Charges from before the start date don't count.

        :param now: A time in the period. Defaults to now.
        :returns: The spending, in the budget's unit.
        """
        now = now or timezone.now()
        start, _ = self.current_period(now)
        return self.measure(get_actuals(self.resource_locator, max(start, self.start_date), now))

    def absolute_actual(self, now: Optional[datetime] = None) -> Decimal:
        """
        Return the resource's spending since the start date.

        :param now: The time up to which charges count. Defaults to now.
        :returns: The spending, in the budget's unit.
        """
        return self.measure(get_actuals(self.resource_locator, self.start_date, now or timezone.now()))

    def status(self, now: Optional[datetime] = None) -> SmarterDictType:
        """
        Describe the budget, the resource's spending and its lock, for the web console, the API and the reports.

        The method queries the charges each time.

        :param now: The time to describe. Defaults to now.
        :returns: The budget's settings; the current period; for each limit, the spending and its percentage of the
            limit, which is None if there is no limit; and whether the resource is locked, with the lock's reason.
        """
        now = now or timezone.now()
        budget: Budget = self.budget  # type: ignore[assignment]
        start, end = self.current_period(now)
        periodic_actual = self.periodic_actual(now)
        absolute_actual = self.absolute_actual(now)
        lock = self.locks.first()  # type: ignore[attr-defined]
        return {
            "budget": budget.name,
            "resource_locator": self.resource_locator,
            "is_active": self.is_active,
            "unit": budget.unit,
            "period": budget.period,
            "action": budget.action,
            "start_date": self.start_date,
            "expires_at": self.expires_at,
            "is_expired": self.is_expired(now),
            "period_start": start,
            "period_end": end,
            "periodic_limit": budget.periodic_limit,
            "periodic_actual": periodic_actual,
            "periodic_percent": _percent(periodic_actual, budget.periodic_limit),
            "absolute_limit": budget.absolute_limit,
            "absolute_actual": absolute_actual,
            "absolute_percent": _percent(absolute_actual, budget.absolute_limit),
            "is_locked": lock is not None and not lock.is_expired,
            "lock_reason": lock.reason if lock else None,
        }

    def series(self, periods: int = 12, now: Optional[datetime] = None) -> list[SmarterDictType]:
        """
        Return the budget and the spending of each of the last billing periods, for a chart.

        It has fewer periods when the budget was attached more recently: the first one contains the start date. Each
        period costs two queries.

        :param periods: The most periods to return, the current one included.
        :param now: A time in the last period. Defaults to now.
        :returns: One dict per period, the oldest first. ``budget`` is the periodic limit, and ``actual`` the spending
            in the budget's unit.
        """
        now = now or timezone.now()
        budget: Budget = self.budget  # type: ignore[assignment]
        current, _ = self.current_period(now)
        first = max(add_periods(budget.period, current, 1 - periods), period_start(budget.period, self.start_date))
        retval = []
        start = first
        while start <= current:
            end = add_periods(budget.period, start, 1)
            actuals = get_actuals(self.resource_locator, max(start, self.start_date), min(end, now))
            retval.append(
                {
                    "period_start": start,
                    "period_end": end,
                    "budget": budget.periodic_limit,
                    "actual": self.measure(actuals),
                    "total_tokens": actuals.total_tokens,
                    "total_cost": actuals.total_cost,
                }
            )
            start = end
        return retval

    # -------------------------------------------------------------------------
    # enforcement
    # -------------------------------------------------------------------------
    def evaluate(self, now: Optional[datetime] = None) -> Optional["ResourceLock"]:
        """
        Compare the spending to the budget, and lock or unlock the resource.

        - When the budget is inactive, or its duration has ended, the lock is removed.
        - When a limit is reached, a budget that blocks creates or updates the lock. A budget that only warns sends
          ``budget_exceeded``, once per billing period.
        - When no limit is reached, the lock is removed. If the spending has reached the warning threshold,
          ``budget_warning`` is sent, once per billing period.

        **Signals:** ``budget_exceeded`` is sent for a new lock, and ``budget_released`` when a lock is removed.

        :param now: The time of the evaluation. Defaults to now.
        :returns: The resource's lock, or None if it isn't locked by this budget.
        """
        now = now or timezone.now()
        budget: Budget = self.budget  # type: ignore[assignment]
        lock: Optional[ResourceLock] = self.locks.first()  # type: ignore[attr-defined]
        if not self.is_active or self.is_expired(now):
            self._release(lock)
            return None

        period_begins, period_ends = self.current_period(now)
        periodic_actual = self.periodic_actual(now) if budget.periodic_limit else Decimal("0")
        absolute_actual = self.absolute_actual(now) if budget.absolute_limit else Decimal("0")
        reason, expiration_date, actual, limit = self._limit_reached(
            budget, periodic_actual, absolute_actual, period_ends
        )

        if reason and budget.action == BudgetAction.BLOCK:
            return self._block(lock, reason, expiration_date, actual, limit, now)

        self._release(lock)
        if reason:
            # BudgetAction.WARN
            if self.exceeded_at is None or self.exceeded_at < period_begins:
                self._exceeded(None, reason, actual, limit, now)
            return None

        self._warn_if_near_limit(budget, periodic_actual, absolute_actual, period_begins, now)
        return None

    def _release(self, lock: Optional["ResourceLock"]) -> None:
        """
        Remove the resource's lock, if it has one, and send ``budget_released``.

        :param lock: The resource's lock, or None.
        """
        if lock:
            lock.delete()
            budget_released.send(sender=self.__class__, resource_constraint=self)

    def _limit_reached(
        self,
        budget: Budget,
        periodic_actual: Decimal,
        absolute_actual: Decimal,
        period_ends: datetime,
    ) -> tuple[Optional[str], Optional[datetime], Decimal, Decimal]:
        """
        Return the limit that the spending has reached: the absolute one if both have been.

        :param budget: The budget.
        :param periodic_actual: The spending in the current billing period.
        :param absolute_actual: The spending since the start date.
        :param period_ends: The end of the current billing period.
        :returns: The reason for a lock, or None if no limit is reached; when a lock would expire, or None if it
            wouldn't; the spending; and the limit. A lock expires no later than the budget does.
        """
        reason, expiration_date, actual, limit = None, None, Decimal("0"), Decimal("0")
        if budget.absolute_limit and absolute_actual >= budget.absolute_limit:
            actual, limit = absolute_actual, budget.absolute_limit
            reason = f"Budget {budget.name}: the limit of {budget.format_amount(limit)} has been reached ({budget.format_amount(actual)} since {self.start_date:%Y-%m-%d})."
        elif budget.periodic_limit and periodic_actual >= budget.periodic_limit:
            actual, limit = periodic_actual, budget.periodic_limit
            expiration_date = period_ends
            period_adjective = BUDGET_PERIOD_ADJECTIVES[budget.period]
            reason = f"Budget {budget.name}: the {period_adjective} limit of {budget.format_amount(limit)} has been reached ({budget.format_amount(actual)} this {budget.period}). It renews at {period_ends:%Y-%m-%d %H:%M %Z}."

        expires_at = self.expires_at
        if reason and expires_at:
            # the lock ends no later than the budget does.
            expiration_date = min(expiration_date, expires_at) if expiration_date else expires_at
        return reason, expiration_date, actual, limit

    # pylint: disable=too-many-arguments
    def _block(
        self,
        lock: Optional["ResourceLock"],
        reason: str,
        expiration_date: Optional[datetime],
        actual: Decimal,
        limit: Decimal,
        now: datetime,
    ) -> "ResourceLock":
        """
        Lock the resource, or update its lock if the reason or the expiration date changed.

        A new lock sends ``budget_exceeded``.

        :param lock: The resource's lock, or None.
        :param reason: A sentence that names the limit that was reached.
        :param expiration_date: When the lock expires, or None if it doesn't.
        :param actual: The spending.
        :param limit: The limit that the spending reached.
        :param now: The time of the evaluation.
        :returns: The resource's lock.
        """
        if lock is None:
            lock = ResourceLock.objects.create(
                resource_constraint=self,
                resource_locator=self.resource_locator,
                expiration_date=expiration_date,
                reason=reason,
            )
            self._exceeded(lock, reason, actual, limit, now)
        elif lock.reason != reason or lock.expiration_date != expiration_date:
            lock.reason = reason
            lock.expiration_date = expiration_date
            lock.save()
        return lock

    def _warn_if_near_limit(
        self,
        budget: Budget,
        periodic_actual: Decimal,
        absolute_actual: Decimal,
        period_begins: datetime,
        now: datetime,
    ) -> None:
        """
        Send ``budget_warning`` if the spending has reached the budget's warning threshold, once per billing period.

        The periodic limit is checked first, and then the absolute one. At most one signal is sent, for the first limit
        whose threshold was reached.

        :param budget: The budget.
        :param periodic_actual: The spending in the current billing period.
        :param absolute_actual: The spending since the start date.
        :param period_begins: The beginning of the current billing period.
        :param now: The time of the evaluation.
        """
        for actual, limit in ((periodic_actual, budget.periodic_limit), (absolute_actual, budget.absolute_limit)):
            if budget.warning_threshold and limit and actual >= limit * budget.warning_threshold / 100:
                if self.warned_at is None or self.warned_at < period_begins:
                    ResourceConstraint.objects.filter(pk=self.pk).update(warned_at=now)
                    self.warned_at = now
                    budget_warning.send(sender=self.__class__, resource_constraint=self, actual=actual, limit=limit)
                break

    def _exceeded(
        self, lock: Optional["ResourceLock"], reason: str, actual: Decimal, limit: Decimal, now: datetime
    ) -> None:
        """
        Record that the budget was exceeded, and send ``budget_exceeded``.

        :param lock: The new lock, or None if the budget only warns.
        :param reason: A sentence that names the limit that was reached.
        :param actual: The spending.
        :param limit: The limit that the spending reached.
        :param now: The time of the evaluation.
        """
        # update() rather than save(), so that the post_save receiver does not evaluate again.
        ResourceConstraint.objects.filter(pk=self.pk).update(exceeded_at=now)
        self.exceeded_at = now
        budget_exceeded.send(
            sender=self.__class__, resource_constraint=self, lock=lock, reason=reason, actual=actual, limit=limit
        )


class ResourceLock(TimestampedModel):
    """
    The refusal of any further spending by a resource, because it has used up one of its budgets.

    A lock works like a prepaid card that is declined because its balance is used up. For example, a student with a
    budget of $10 per month reaches $10 on the 24th. Smarter creates a ResourceLock, and the student's next prompt is
    answered with the budget's message instead of an LLM's reply. On the first of the next month, the lock expires and
    the student can continue.

    A lock stops only spending. The student can still sign in and read earlier conversations, and an administrator can
    still view, change and delete the resource, for example to raise its budget.

    :meth:`ResourceConstraint.evaluate` creates the lock, and deletes it when the limit no longer applies.
    :func:`charge_authorization` looks for one before every charge, and raises :class:`SmarterBudgetExceededError` if
    it finds one.

    **Fields**

    - ``resource_constraint``: the budget and resource that it enforces.
    - ``resource_locator``: a copy of the constraint's record locator, so that the check needs no join.
    - ``expiration_date``: the end of the billing period or of the budget's duration, whichever is first. It is null
      when the resource has used an absolute limit of a budget without a duration: such a lock stays until the budget is
      raised, deactivated or detached.
    - ``reason``: a sentence that names the limit that was reached and the spending.

    An expired lock has no effect, even before the hourly evaluation deletes it. Read :attr:`message` for the text to
    show to people.
    """

    resource_constraint = models.ForeignKey(
        ResourceConstraint,
        on_delete=models.CASCADE,
        related_name="locks",
        help_text="The resource constraint that this lock is associated with.",
    )
    resource_locator = models.CharField(
        max_length=255,
        db_index=True,
        help_text="The TimestampedModel.resource_locator of the resource that this lock is associated with.",
    )
    expiration_date = models.DateTimeField(
        null=True,
        blank=True,
        help_text="The date and time when this lock will expire. If null, the lock will not expire until it is manually removed.",
    )
    reason = models.TextField(blank=True, default="", help_text="Which limit was reached.")

    def __str__(self) -> str:
        return f"{self.resource_locator}: {self.reason}"

    @property
    def is_expired(self) -> bool:
        """
        Return whether the lock's expiration date has passed.

        :returns: False for a lock that doesn't expire.
        """
        return self.expiration_date is not None and self.expiration_date <= timezone.now()

    @property
    def message(self) -> str:
        """
        Return what people are told when the lock refuses their request.

        :returns: The budget's own message, or else the lock's reason, or else a general sentence.
        """
        budget = self.resource_constraint.budget
        if budget and budget.message:
            return budget.message
        if self.reason:
            return self.reason
        return "A budget forbids more charges."


def _percent(actual: Decimal, limit: Decimal) -> Optional[float]:
    """
    Return an amount as a percentage of a limit, to one decimal place.

    :param actual: The amount.
    :param limit: The limit.
    :returns: The percentage, or None if the limit is 0, which means that there is no limit.
    """
    return round(float(actual / limit * 100), 1) if limit else None


@cache_results(timeout=LOCK_CACHE_TIMEOUT)
def get_resource_lock_message(resource_locator: str) -> Optional[str]:
    """
    Return the message of the lock that forbids charges to a resource, or None if there is none.

    It is cached for a minute, because it is read before every charge. Saving or deleting a lock clears it at once. A
    lock that merely expires can keep refusing charges until the minute has passed.

    :param resource_locator: The resource's record locator.
    :returns: The message of an unexpired lock of an active constraint, or None.
    """
    lock = (
        ResourceLock.objects.filter(resource_locator=resource_locator, resource_constraint__is_active=True)
        .filter(Q(expiration_date__isnull=True) | Q(expiration_date__gt=timezone.now()))
        .select_related("resource_constraint__budget")
        .first()
    )
    return lock.message if lock else None


def charge_authorization(resource_locator: Union[list[str], str], on_behalf_of: Optional[str] = None) -> bool:
    """
    Check that no budget forbids charges to the resources that a request is about to spend on.

    Call it before anything that costs money, such as a call to an LLM. The harness, the Proxies, vector searches and
    transcriptions do. It checks for locks, and doesn't add up any spending, so it is cheap.

    **Example**::

        charge_authorization([llmclient.record_locator, user_profile.record_locator], "MyHarness")

    **Signals:** ``charge_authorized`` for each resource that may be charged, and ``charge_declined`` for the first that
    may not.

    :param resource_locator: The record locator of the resource, or a list of them. Empty ones are skipped.
    :param on_behalf_of: The name of the code or the kind of charge that asks, which only the signals receive.
    :returns: True. It never returns False.
    :raises SmarterBudgetExceededError: If a lock forbids charges to one of the resources.
    """
    if isinstance(resource_locator, str):
        resource_locator = [resource_locator]

    for resource in resource_locator:
        if not resource:
            continue
        message = get_resource_lock_message(resource)
        if message:
            charge_declined.send(sender=charge_authorization, record_locator=resource, charge=on_behalf_of)
            raise SmarterBudgetExceededError(message, resource_locator=resource)
        charge_authorized.send(sender=charge_authorization, record_locator=resource, charge=on_behalf_of)
    return True


def evaluate_resource_constraints(resource_locator: str, now: Optional[datetime] = None) -> list["ResourceLock"]:
    """
    Evaluate every active budget that is attached to a resource.

    It is called after each new charge to the resource. An error in one evaluation is logged, and the others continue.

    :param resource_locator: The resource's record locator.
    :param now: The time of the evaluation. Defaults to now.
    :returns: The resource's locks.
    """
    retval = []
    for constraint in ResourceConstraint.objects.filter(
        resource_locator=resource_locator, is_active=True
    ).select_related("budget"):
        try:
            lock = constraint.evaluate(now)
            if lock:
                retval.append(lock)
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.error("failed for %s: %s", constraint, e)
    return retval


def evaluate_budgets(now: Optional[datetime] = None) -> int:
    """
    Delete the locks that no longer apply, and evaluate every active budget of every resource.

    Celery Beat runs it hourly, with the task ``evaluate_budget_constraints``, so that resources are unlocked at the end
    of a billing period even when nobody uses them. An error in one evaluation is logged, and the others continue.

    :param now: The time of the evaluation. Defaults to now.
    :returns: The number of resource constraints that are locked.
    """
    now = now or timezone.now()
    for lock in ResourceLock.objects.filter(Q(expiration_date__lte=now) | Q(resource_constraint__is_active=False)):
        budget_released.send(sender=ResourceConstraint, resource_constraint=lock.resource_constraint)
        lock.delete()
    retval = 0
    for constraint in ResourceConstraint.objects.filter(is_active=True).select_related("budget"):
        try:
            if constraint.evaluate(now):
                retval += 1
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.error("failed for %s: %s", constraint, e)
    return retval


__all__ = [
    "Budget",
    "BudgetAction",
    "BudgetPeriod",
    "BudgetUnit",
    "ResourceConstraint",
    "ResourceLock",
    "SmarterBudgetExceededError",
    "SmarterChargeAuthorizationError",
    "charge_authorization",
    "evaluate_budgets",
    "evaluate_resource_constraints",
    "get_resource_lock_message",
    "is_visible",
    "RESOURCE_MODELS",
    "resolve_resource",
    "resource_to_manifest",
]
