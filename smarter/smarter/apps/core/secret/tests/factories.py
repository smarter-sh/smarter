"""Factories that create and delete the Secrets of the tests."""

from datetime import datetime
from typing import Optional

from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.secret.models import Secret
from smarter.common.utils import to_snake_case
from smarter.lib import logging
from smarter.lib.django import waffle


# pylint: disable=W0613
def should_log(level):
    """
    Return True if the ``ACCOUNT_LOGGING`` waffle switch is on, which enables this module's logger.

    :param level: The log level, which is ignored.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.ACCOUNT_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


def secret_factory(
    user_profile: UserProfile, name: str, description: str, value: str, expiration: Optional[datetime] = None
) -> Secret:
    """
    Create a Secret, with its value encrypted.

    The caller deletes the Secret, e.g. with :func:`factory_secret_teardown`.

    :param user_profile: The Secret's owner.
    :param name: The Secret's name, which is converted to snake_case.
    :param description: The Secret's description.
    :param value: The plain text value.
    :param expiration: When the Secret expires, or None if it never does.
    :returns: The saved Secret.
    """
    encrypted_value = Secret.encrypt(value)
    secret = Secret.objects.create(
        user_profile=user_profile,
        name=to_snake_case(name),
        description=description,
        encrypted_value=encrypted_value,
        expires_at=expiration,
    )
    logger.debug("Created secret: %s", secret)
    return secret


def factory_secret_teardown(secret: Secret):
    """
    Delete a Secret, which may already have been deleted.

    :param secret: The Secret, or None to delete nothing.
    :raises Exception: If the deletion fails for any other reason, after logging it.
    """
    try:
        if secret:
            lbl = str(secret)
            secret.delete()
            logger.debug("Deleted secret: %s", lbl)
    except Secret.DoesNotExist:
        pass
    except Exception as e:
        logger.error("Error deleting secret: %s", e)
        raise
