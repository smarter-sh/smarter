"""
The Pydantic models of the User manifest, which describes a person and the accounts to which they belong.

A person has one user on the platform, and one manifest, even if they belong to several accounts.

- :mod:`~smarter.apps.core.identity.manifest.models.user.model`: the manifest as a whole. Start here.
- :mod:`~smarter.apps.core.identity.manifest.models.user.metadata`: ``metadata``, the name and the username.
- :mod:`~smarter.apps.core.identity.manifest.models.user.spec`: ``spec``, the person's details, and their role in each
  account.
- :mod:`~smarter.apps.core.identity.manifest.models.user.status`: ``status``, what Smarter knows about the user, such as
  when they last signed in and what they own.
- :mod:`~smarter.apps.core.identity.manifest.models.user.const`: the name of the kind.
"""
