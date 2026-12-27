"""
The Pydantic models of the manifests of accounts, users and budgets, by kind.

The models validate a manifest before anything is saved, and the JSON Schema of each kind is generated from them.

- :mod:`~smarter.apps.core.identity.manifest.models.account`: a group of users who belong together.
- :mod:`~smarter.apps.core.identity.manifest.models.user`: a person, and the accounts to which they belong.
- :mod:`~smarter.apps.core.identity.manifest.models.budget`: a spending limit, and what it applies to.

Each package has the same modules: ``model`` for the manifest as a whole, ``metadata``, ``spec`` and ``status`` for its
sections, and ``const`` for the name of the kind.
"""
