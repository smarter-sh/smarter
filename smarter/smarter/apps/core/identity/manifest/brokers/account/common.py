"""
What the modules of the Account broker share: the exception, the serializer, the logger and the result limit.

Each of the broker's modules extends the class of another, so whatever two of them need has to be in a module that none
of them defines.

- :class:`SAMAccountBrokerError` is the error that a user sees when a command on an account fails.
- :class:`AccountSerializer` defines the columns of ``smarter get accounts``.
- ``MAX_RESULTS`` is the maximum number of accounts that ``smarter get accounts`` returns.
- ``logger`` logs while the ``ACCOUNT_LOGGING`` or ``MANIFEST_LOGGING`` waffle switch is active.
"""

from rest_framework.serializers import ModelSerializer

from smarter.apps.core.account.models import Account
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.broker import (
    SAMBrokerError,
)

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING, SmarterWaffleSwitches.MANIFEST_LOGGING]
)


MAX_RESULTS = 1000


class AccountSerializer(ModelSerializer):
    """
    Serializes an account as one row of the output of ``smarter get accounts``.

    The ``get`` command creates one for each account, and another without an account from which it derives the column
    titles. Its fields are a summary of the account. The complete record is the manifest that ``describe`` returns,
    which a client requests with the row's ``name``.
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        model = Account
        # name comes first: describe, apply and delete find an account by its name, so a client
        # goes from a listed account to its manifest with it.
        fields = ["name", "account_number", "company_name", "created_at", "updated_at"]


class SAMAccountBrokerError(SAMBrokerError):
    """
    Raised when a command on an account cannot be completed, for example because its number belongs to another account.

    The API returns the message to the client as a journaled error response, so it must be written for the person who
    ran the command. More specific conditions, such as an account that does not exist, raise a subclass of
    :class:`~smarter.lib.manifest.broker.SAMBrokerError` of their own.
    """

    @property
    def get_formatted_err_message(self):
        """The prefix that identifies the Account broker in the text of its errors."""
        return "Smarter API Account Manifest Broker Error"
