"""
The Pydantic models of the Secret manifest, with one module for each of its sections.

Read them to learn which fields a manifest has, and which values are valid:

- :mod:`~smarter.apps.core.secret.manifest.models.secret.model`: the manifest as a whole. Start here.
- :mod:`~smarter.apps.core.secret.manifest.models.secret.metadata`: ``metadata``, the name by which other manifests
  refer to the credential.
- :mod:`~smarter.apps.core.secret.manifest.models.secret.spec`: ``spec``, the credential, its expiration date, and
  whether it is shared.
- :mod:`~smarter.apps.core.secret.manifest.models.secret.status`: ``status``, the owner, and when the credential was
  last read.
- :mod:`~smarter.apps.core.secret.manifest.models.secret.const`: the name of the kind.
"""
