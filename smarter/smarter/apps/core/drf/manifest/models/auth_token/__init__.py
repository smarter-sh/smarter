"""
The Pydantic models of an API key's manifest, with one module for each of its sections.

Read them to learn which fields a manifest of the kind ``AuthToken`` has, and which values are valid:

- :mod:`~smarter.apps.core.drf.manifest.models.auth_token.model`: the manifest as a whole. Start here.
- :mod:`~smarter.apps.core.drf.manifest.models.auth_token.metadata`: ``metadata``, the key's name and what it is for.
- :mod:`~smarter.apps.core.drf.manifest.models.auth_token.spec`: ``spec``, the key's owner, whether it is active, and
  from where it may be used.
- :mod:`~smarter.apps.core.drf.manifest.models.auth_token.status`: ``status``, what Smarter knows about the key, such as
  when it was last used.
- :mod:`~smarter.apps.core.drf.manifest.models.auth_token.const`: the name of the kind.
- :mod:`~smarter.apps.core.drf.manifest.models.auth_token.deprecated`: the manifest of the deprecated kind
  ``SmarterAuthToken``, which has the same sections.
"""
