"""
The conversion between a Secret manifest, which is plain text, and the encrypted row in the database.

The package has one module, :mod:`~smarter.apps.core.secret.manifest.transformers.secret`. The broker in
:mod:`~smarter.apps.core.secret.manifest.brokers.secret` uses its
:class:`~smarter.apps.core.secret.manifest.transformers.secret.SecretTransformer` to find the user's Secret, encrypt
the new value, and save it.
"""
