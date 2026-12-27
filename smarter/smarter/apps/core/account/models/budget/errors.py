"""
The errors with which Smarter refuses to spend money.

A request that would exceed a budget ends before it costs anything, and the person who made it reads why. The code that
is about to spend calls :func:`~smarter.apps.core.account.models.budget.charge_authorization`, which raises one of these
errors, and the code that answers the request catches it and shows its message.
"""

from typing import Optional

from smarter.common.exceptions import SmarterException


class SmarterChargeAuthorizationError(SmarterException):
    """
    Raised when Smarter refuses a charge before it is made.

    It is the base class of :class:`SmarterBudgetExceededError`, which is the only reason that
    :func:`~smarter.apps.core.account.models.budget.charge_authorization` has to refuse one. Catch this class to handle
    any later reason as well, as the Proxy does.
    """


class SmarterBudgetExceededError(SmarterChargeAuthorizationError):
    """
    Raised when a budget's lock forbids charges to a resource.

    :func:`~smarter.apps.core.account.models.budget.charge_authorization` raises it before any spending, so the request
    made no charge. The caller ends the request and shows the error's message to the person who made it, e.g. in the
    chat window: the message is the budget's own ``message``, or else a description of the limit that was reached.

    :param message: The text to show.
    :param resource_locator: The record locator of the locked resource, e.g. ``llmclient-rc2x``. It isn't part of the
        message.
    """

    def __init__(self, message: str = "", resource_locator: Optional[str] = None):
        self.resource_locator = resource_locator
        super().__init__(message)


__all__ = [
    "SmarterBudgetExceededError",
    "SmarterChargeAuthorizationError",
]
