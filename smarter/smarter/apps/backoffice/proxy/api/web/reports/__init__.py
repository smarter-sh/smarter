"""
The web console's api of a Proxy's reports.

- :mod:`~smarter.apps.backoffice.proxy.api.web.reports.usage`: ``/api/web/proxy/usage/<proxy id>/``, the Usage tab's
  report.
- :mod:`~smarter.apps.backoffice.proxy.api.web.reports.usage_contract`: its requests and responses, as Pydantic models,
  and their JSON Schema, ``proxy-usage.schema.json``.

The reports themselves are built by :mod:`smarter.apps.backoffice.proxy.reports`.
"""
