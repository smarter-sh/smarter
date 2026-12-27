"""
The Secret manifest: how a user gives Smarter a credential, and what Smarter does with it.

A user writes a password or an API key in a YAML document, and sends it with ``smarter apply``. The package has a part
for each step from the document to the encrypted value in the database:

- :mod:`~smarter.apps.core.secret.manifest.models` defines what a manifest may contain. Read it to learn what one may
  write.
- :mod:`~smarter.apps.core.secret.manifest.brokers` carries out the commands, such as ``apply`` and ``describe``. Read
  it to learn who may do what.
- :mod:`~smarter.apps.core.secret.manifest.transformers` encrypts the credential, and saves it.

:mod:`~smarter.apps.core.secret.manifest.enum` names the keys of a manifest, for code that reads one as a dictionary.
"""
