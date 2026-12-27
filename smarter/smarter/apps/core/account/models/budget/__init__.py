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

**The modules**

- :mod:`~smarter.apps.core.account.models.budget.budget`: the limits, and attaching them to a resource.
- :mod:`~smarter.apps.core.account.models.budget.constraint`: one budget on one resource, and its evaluation.
- :mod:`~smarter.apps.core.account.models.budget.enforcement`: the check before a charge, and the evaluations after it.
- :mod:`~smarter.apps.core.account.models.budget.errors`: the errors that refuse a charge.
- :mod:`~smarter.apps.core.account.models.budget.lock`: the refusal of further charges.
- :mod:`~smarter.apps.core.account.models.budget.periods`: hours, days, weeks and months of the calendar.
- :mod:`~smarter.apps.core.account.models.budget.resources`: finding the resource of a budget, and who may see it.

Import the names from the package, which exports them all.
"""

from .budget import Budget, BudgetAction, BudgetUnit
from .constraint import ResourceConstraint
from .enforcement import (
    charge_authorization,
    evaluate_budgets,
    evaluate_resource_constraints,
    get_resource_lock_message,
)
from .errors import SmarterBudgetExceededError, SmarterChargeAuthorizationError
from .lock import ResourceLock
from .periods import BUDGET_PERIOD_ADJECTIVES, BudgetPeriod, add_periods, period_start
from .resources import (
    is_visible,
    nameable_kinds,
    resolve_resource,
    resource_locators_for,
    resource_model,
    resource_to_manifest,
)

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
    "nameable_kinds",
    "resolve_resource",
    "resource_model",
    "resource_to_manifest",
    "resource_locators_for",
    "BUDGET_PERIOD_ADJECTIVES",
    "add_periods",
    "period_start",
]
