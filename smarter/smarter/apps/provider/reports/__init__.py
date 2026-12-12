"""
A Provider's usage reports, and the Model costs reports of every Provider.

- :mod:`~smarter.apps.provider.reports.usage`: the web console's Reports tab, built from
  :class:`~smarter.apps.provider.models.ProviderRequestRecord` rows, and for a superuser, the provider's own billing
  (:mod:`smarter.apps.provider.billing`).
- :mod:`~smarter.apps.provider.reports.model_costs`: what each model of every Provider costs, and one model's usage.
"""
