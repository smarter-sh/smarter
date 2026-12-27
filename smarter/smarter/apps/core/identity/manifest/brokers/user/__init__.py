"""
The User broker: how the ``smarter`` command line manages the people who use the platform.

A user is a person who signs in, and belongs to one or more accounts, such as the departments of a company or the
sections of a course. An administrator can describe the person in a manifest, and the broker makes the platform match
it. :class:`SAMUserBroker` translates between the manifest and the Django models: the ``User``, who is the person, and
one ``UserProfile`` for each account to which the person belongs.

**How the package is organized**

The broker is one class that is divided among several modules. Each module defines a class that extends the class of the
previous one:

1. :mod:`~smarter.apps.core.identity.manifest.brokers.user.identity`: which user the broker works on.
2. :mod:`~smarter.apps.core.identity.manifest.brokers.user.conversion`: the conversion between the manifest and the
   Django models.
3. :mod:`~smarter.apps.core.identity.manifest.brokers.user.authority`: who may change a user, and how the changes are
   applied.
4. :mod:`~smarter.apps.core.identity.manifest.brokers.user.dependencies`: the resources that the user owns.
5. :mod:`~smarter.apps.core.identity.manifest.brokers.user.commands`: the commands.

:mod:`~smarter.apps.core.identity.manifest.brokers.user.common` contains the constants and the exception that they
share.

**How it works**

For example, a superuser applies the manifest of Maria, whose ``spec.accounts`` lists the two class sections that she
teaches:

1. ``apply()`` checks that whoever sent the manifest is a superuser, and calls the checks in ``authority``.
2. ``apply_user_fields()`` copies her name, email address and status onto a new ``User``, and ``apply()`` saves it.
3. ``apply_memberships()`` creates a ``UserProfile`` in the account of each section. A new profile also gets Maria the
   platform's welcome email: see :class:`~smarter.apps.core.account.models.UserProfile`.
4. ``cache_invalidations()`` discards her cached profiles.

Steps 2 and 3 run in one database transaction, so a manifest that names an unknown account creates no user.
"""

from .commands import UserBrokerCommands
from .common import SAMUserBrokerError


class SAMUserBroker(UserBrokerCommands):
    """
    The broker of User manifests, with which an administrator manages the people who can sign in to a platform.

    A user is one person, such as an employee, an instructor or a student, who belongs to one or more accounts. The
    broker creates and changes users from manifests, lists them, describes one as a manifest, and locks out or deletes
    one who leaves. The API creates one broker for each request.

    The user is identified by the manifest's ``metadata.name``, or by the request's ``name`` query parameter if there is
    no manifest, which is compared with the username. The class itself is empty: its base classes, one per module of
    this package, implement everything.

    **Commands**

    - ``apply``, ``delete``, ``deploy`` and ``undeploy`` are for superusers only. ``deploy`` activates a user, and
      ``undeploy`` deactivates one.
    - ``get`` lists the users of the requester's account, and ``describe`` returns one of them as a manifest.
    - ``example_manifest`` returns a complete example, and ``logs`` always returns empty logs.
    - ``prompt`` raises :class:`~smarter.lib.manifest.broker.SAMBrokerNotImplementedError`.

    **Two different users**

    ``brokered_user`` is the user that the manifest describes. ``user``, which the broker inherits, is the one who made
    the request.

    **Example**

    .. code-block:: python

        broker = SAMUserBroker(request, name="maria")
        if broker.manifest:
            print(broker.manifest.spec.config.email)
    """


__all__ = ["SAMUserBroker", "SAMUserBrokerError"]
