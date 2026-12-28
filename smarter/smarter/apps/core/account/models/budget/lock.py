"""
The ResourceLock model: the record that a resource has used up a budget, and may not spend any more.

A budget could be enforced by adding up a resource's charges before each prompt, but that is slow. Smarter instead adds
them up after each charge, and creates a :class:`ResourceLock` when a limit is reached. The check before a prompt then
only looks for a lock. See :func:`~smarter.apps.core.account.models.budget.charge_authorization`.
"""

from django.db import models
from django.utils import timezone

from smarter.lib.django.models import TimestampedModel

from .constraint import ResourceConstraint


class ResourceLock(TimestampedModel):
    """
    The refusal of any further spending by a resource, because it has used up one of its budgets.

    A lock works like a prepaid card that is declined because its balance is used up. For example, a student with a
    budget of $10 per month reaches $10 on the 24th. Smarter creates a ResourceLock, and the student's next prompt is
    answered with the budget's message instead of an LLM's reply. On the first of the next month, the lock expires and
    the student can continue.

    A lock stops only spending. The student can still sign in and read earlier conversations, and an administrator can
    still view, change and delete the resource, for example to raise its budget.

    :meth:`~smarter.apps.core.account.models.budget.ResourceConstraint.evaluate` creates the lock, and deletes it when
    the limit no longer applies. :func:`~smarter.apps.core.account.models.budget.charge_authorization` looks for one
    before every charge, and raises :class:`~smarter.apps.core.account.models.budget.SmarterBudgetExceededError` if it
    finds one.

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
        help_text="The TimestampedModel.record_locator of the resource that this lock is associated with.",
    )
    expiration_date = models.DateTimeField(
        null=True,
        blank=True,
        help_text="The date and time when this lock will expire. If null, the lock will not expire until it is manually removed.",
    )
    reason = models.TextField(blank=True, default="", help_text="Which limit was reached.")

    def __str__(self) -> str:
        """
        Return the locked resource and the reason for the lock.

        :returns: The text, in the format ``<record locator>: <reason>``.
        """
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


__all__ = [
    "ResourceLock",
]
