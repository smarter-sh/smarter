"""
The Account broker: how the ``smarter`` command line creates, changes and describes accounts.

An account is a group of users who belong together, such as a company, a department or a class section. An administrator
can describe one in a manifest, and the broker makes the platform match it. :class:`SAMAccountBroker` translates between
the manifest and an :class:`~smarter.apps.core.account.models.Account`, and has a method for each command.

**How the package is organized**

The broker is one class that is divided among several modules. Each module defines a class that extends the class of the
previous one:

1. :mod:`~smarter.apps.core.identity.manifest.brokers.account.identity`: which account the broker works on.
2. :mod:`~smarter.apps.core.identity.manifest.brokers.account.conversion`: the conversion between the manifest and the
   Django model.
3. :mod:`~smarter.apps.core.identity.manifest.brokers.account.authority`: the rules for an account's number.
4. :mod:`~smarter.apps.core.identity.manifest.brokers.account.dependencies`: the users who belong to the account.
5. :mod:`~smarter.apps.core.identity.manifest.brokers.account.commands`: the commands.

:mod:`~smarter.apps.core.identity.manifest.brokers.account.common` contains the constants, the serializer and the
exception that they share.

**How it works**

For example, a superuser applies the manifest of a new account, ``biology_101``:

1. ``apply()`` checks that the user is a superuser.
2. ``brokered_account`` finds no account with the name, so ``apply()`` creates a new one.
3. ``apply_account_number()`` gives the account the number in the manifest. If the manifest has none, the account gets a
   random number when it is saved.
4. ``manifest_to_django_orm()`` converts the manifest into the model's fields, and ``apply()`` saves them.
5. ``cache_invalidations()`` discards the cached copies of the account.
"""

from .commands import (
    AccountBrokerCommands,
)
from .common import (
    SAMAccountBrokerError,
)


class SAMAccountBroker(AccountBrokerCommands):
    """
    The broker of Account manifests, with which an administrator manages the groups of users on a platform.

    An account is a group of users who belong together, such as a company, a department or a class section. The broker
    creates and changes accounts from manifests, lists them, and describes an existing one as a manifest. The API
    creates one broker for each request.

    The account is identified by the manifest's ``metadata.name``, or by the request's ``name`` query parameter if there
    is no manifest. The class itself is empty: its base classes, one per module of this package, implement everything.

    **Commands**

    - ``apply``, ``get`` and ``describe`` are for superusers only.
    - ``example_manifest`` returns a complete example, and ``logs`` always returns empty logs.
    - ``delete``, ``deploy``, ``undeploy`` and ``prompt`` raise
      :class:`~smarter.lib.manifest.broker.SAMBrokerNotImplementedError`.

    **Two different accounts**

    ``brokered_account`` is the account that the manifest describes. ``account``, which the broker inherits, is the
    account of the user who made the request.

    **Example**

    .. code-block:: python

        broker = SAMAccountBroker(request, name="biology_101")
        if broker.manifest:
            print(broker.manifest.spec.config.companyName)

    :attr:`manifest` is None if the request has no manifest and no account has the name.
    """


__all__ = ["SAMAccountBroker", "SAMAccountBrokerError"]
