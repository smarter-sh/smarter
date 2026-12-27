"""
The manifests of accounts, users and budgets: what each may contain, and what Smarter does with it.

Each of the three kinds has two halves, which have the same place in every app that has manifests:

- :mod:`~smarter.apps.core.identity.manifest.models` defines the fields of each manifest, as Pydantic models. Read it to
  learn what one may write.
- :mod:`~smarter.apps.core.identity.manifest.brokers` carries out commands such as ``smarter apply``. Read it to learn
  what happens then, and who may do it.

:mod:`~smarter.apps.core.identity.manifest.enum` names the keys of the ``spec`` of Account and User manifests.
"""
