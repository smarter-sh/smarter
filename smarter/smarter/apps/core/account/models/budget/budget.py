"""
The Budget model: a spending limit that an operator defines once, and attaches to any number of resources.

:class:`Budget` holds the limits, e.g. $10 per month, and what happens when one is reached. :class:`BudgetUnit` says
whether the limits count dollars or tokens, and :class:`BudgetAction` whether reaching one blocks further spending.

:meth:`Budget.attach` applies a budget to a resource, by creating a
:class:`~smarter.apps.core.account.models.budget.ResourceConstraint`, which compares the resource's spending to the
limits.
"""

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Optional, Union

from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone

from smarter.apps.core.account.models.user_profile import UserProfile
from smarter.apps.core.platform.models import MetaDataModel
from smarter.common.exceptions import SmarterValueError
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.validators import SmarterValidator

from .periods import BudgetPeriod
from .resources import is_visible, resource_locators_for

if TYPE_CHECKING:
    from .constraint import ResourceConstraint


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

    A Budget limits nothing by itself. :meth:`attach` applies it to one resource, such as a UserProfile, an LLMClient or
    an API key, and creates a :class:`~smarter.apps.core.account.models.budget.ResourceConstraint`. Each resource is
    then measured separately: thirty students who have the same $10 budget may spend $10 each, and one who runs out
    doesn't affect the others.

    When a resource reaches a limit, a :class:`~smarter.apps.core.account.models.budget.ResourceLock` refuses its next
    charge until the limit no longer applies. The spending itself is recorded in
    :class:`~smarter.apps.core.account.models.Charge`.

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
        """
        Return the name of the budget.

        :returns: The name.
        """
        return str(self.name)

    def is_readable_by(self, user) -> bool:
        """
        Return whether a user may read this budget.

        A superuser may read every budget. Any other user may read one that is attached to a resource whose budgets they
        may see, as :func:`~smarter.apps.core.account.models.budget.is_visible` decides for their selected UserProfile.

        A Budget has no owner, so :func:`smarter.apps.backoffice.console.resource_detail.readable_instance` calls this
        method instead of comparing owners.

        :param user: The user.
        :returns: True if they may read it.
        """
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
        # constraint.py imports this module, so it can be imported only when the method runs.
        # pylint: disable=import-outside-toplevel
        from .constraint import ResourceConstraint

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
        # pylint: disable=import-outside-toplevel
        from .constraint import ResourceConstraint

        constraints = ResourceConstraint.objects.filter(
            budget=self, resource_locator__in=resource_locators_for(resource)
        )
        retval = constraints.count()
        constraints.delete()
        return retval


__all__ = [
    "Budget",
    "BudgetAction",
    "BudgetUnit",
]
