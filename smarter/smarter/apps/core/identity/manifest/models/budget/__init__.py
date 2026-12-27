"""
The Pydantic models of the Budget manifest, which describes a spending limit and what it applies to.

- :mod:`~smarter.apps.core.identity.manifest.models.budget.model`: the manifest as a whole. Start here.
- :mod:`~smarter.apps.core.identity.manifest.models.budget.metadata`: ``metadata``, the budget's name, which is unique
  on the whole platform.
- :mod:`~smarter.apps.core.identity.manifest.models.budget.spec`: ``spec``, the limits, and the people and resources to
  which they apply.
- :mod:`~smarter.apps.core.identity.manifest.models.budget.status`: ``status``, what each of them has spent.
- :mod:`~smarter.apps.core.identity.manifest.models.budget.const`: the name of the kind, and the limits of what a
  manifest may contain.

The models only describe a budget. :mod:`smarter.apps.core.account.models.budget` enforces it.
"""
