"""The constants, the serializer and the error class that the Account broker's modules share."""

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
    """Account serializer for smarter api."""

    # pylint: disable=missing-class-docstring
    class Meta:
        model = Account
        # name comes first: describe, apply and delete find an account by its name, so a client
        # goes from a listed account to its manifest with it.
        fields = ["name", "account_number", "company_name", "created_at", "updated_at"]


class SAMAccountBrokerError(SAMBrokerError):
    """Base exception for Smarter API Account Broker handling."""

    @property
    def get_formatted_err_message(self):
        """The label of this error, used in its string form."""
        return "Smarter API Account Manifest Broker Error"
