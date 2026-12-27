"""
The Pydantic models of the Account manifest, which describes a group of users who belong together.

The group can be a company, a functional area, a class section or any other organizational unit. The manifest doesn't
list its users. Each User manifest names the accounts of its user instead.

- :mod:`~smarter.apps.core.identity.manifest.models.account.model`: the manifest as a whole. Start here.
- :mod:`~smarter.apps.core.identity.manifest.models.account.metadata`: ``metadata``, the account's name and number.
- :mod:`~smarter.apps.core.identity.manifest.models.account.spec`: ``spec``, the group's details, the account above it,
  and what it shares.
- :mod:`~smarter.apps.core.identity.manifest.models.account.status`: ``status``, what Smarter knows about the account,
  such as its users.
- :mod:`~smarter.apps.core.identity.manifest.models.account.const`: the name of the kind.
"""
