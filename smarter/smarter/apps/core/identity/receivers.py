# pylint: disable=unused-argument
"""Django signal receivers of the identity app."""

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
    Log that an Account, User or Budget broker is ready, at DEBUG: it is sent for every manifest applied.

    :param sender: The broker's class.
    :param broker: The broker.
    """
    logger.debug("%s is ready", sender.__name__)
