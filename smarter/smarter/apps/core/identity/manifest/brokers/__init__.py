"""
The brokers of accounts, users and budgets, which carry out the ``smarter`` command line's commands on them.

A broker is the class that knows what ``apply``, ``get``, ``describe`` and ``delete`` mean for one kind of resource:

- :mod:`~smarter.apps.core.identity.manifest.brokers.account`: the broker of the kind ``Account``.
- :mod:`~smarter.apps.core.identity.manifest.brokers.user`: the broker of the kind ``User``.
- :mod:`~smarter.apps.core.identity.manifest.brokers.budget`: the broker of the kind ``Budget``.

:mod:`~smarter.apps.core.identity.manifest.brokers.owned` finds everything that a person owns, because a user who still
owns something can't be deleted. :class:`~smarter.apps.core.identity.apps.IdentityConfig` registers the brokers.
"""
