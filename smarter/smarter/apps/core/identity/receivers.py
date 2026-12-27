# pylint: disable=unused-argument
"""
Signal receivers of the Identity app, which log when a broker starts to work on an account, a user or a budget.

If someone reports that a manifest had no effect, the first question is whether it reached its broker at all. A broker
sends the ``broker_ready`` signal once it can process commands, and :func:`log_broker_ready` records it in the log.

The entries are at DEBUG, and appear only while the ``RECEIVER_LOGGING`` or ``ACCOUNT_LOGGING`` waffle switch is active.
:class:`~smarter.apps.core.identity.apps.IdentityConfig` imports this module when Django starts, which connects the
receiver.

The module logs nothing about the accounts, users and budgets themselves. The receivers of their signals are in
:mod:`smarter.apps.core.account.receivers`.
"""

from django.dispatch import receiver

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .signals import broker_ready

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.RECEIVER_LOGGING, SmarterWaffleSwitches.ACCOUNT_LOGGING]
)


@receiver(broker_ready, dispatch_uid=f"{__name__}.broker_ready")
def log_broker_ready(sender, broker, **kwargs):
    """
    Log, at DEBUG, that an Account, User or Budget broker is ready.

    The level is DEBUG because every manifest that is applied sends the signal.

    :param sender: The broker's class.
    :param broker: The broker.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.debug("%s is ready", sender.__name__)
