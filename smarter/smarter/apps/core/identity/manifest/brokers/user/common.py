"""
What the modules of the User broker share: the exception, the logger, and which fields of a user may be logged.

Each of the broker's modules extends the class of another, so whatever two of them need has to be in a module that none
of them defines.

- :class:`SAMUserBrokerError` is the error that a person sees when a command on a user fails.
- ``LOGGED_FIELDS`` lists the fields of a ``User`` that a log message may contain. A ``User`` includes the hash of the
  password, so code that logs one must serialize only these fields.
- ``logger`` logs while the ``ACCOUNT_LOGGING`` or ``MANIFEST_LOGGING`` waffle switch is active.
"""

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.broker import (
    SAMBrokerError,
)

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING, SmarterWaffleSwitches.MANIFEST_LOGGING]
)

#: The User fields that log messages may show. Not ``password``, the password's hash.
LOGGED_FIELDS = (
    "username",
    "email",
    "first_name",
    "last_name",
    "is_active",
    "is_staff",
    "is_superuser",
    "last_login",
    "date_joined",
)

MAX_RESULTS = 1000
"""
A maximum number of users for list operations, to avoid slow queries and very large responses.

``get`` doesn't apply it: it returns every user of the account.

TODO: Make this configurable via smarter_settings.
"""


class SAMUserBrokerError(SAMBrokerError):
    """
    Raised when a command on a user cannot be completed, for example because the applier lacks the authority.

    The API returns the message to the client as a journaled error response, so it must be written for the person who
    ran the command, and must never contain a password. More specific conditions, such as a user who does not exist,
    raise a subclass of :class:`~smarter.lib.manifest.broker.SAMBrokerError` of their own.
    """

    @property
    def get_formatted_err_message(self):
        """The prefix that identifies the User broker in the text of its errors."""
        return "Smarter API User Manifest Broker Error"
