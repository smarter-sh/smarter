"""
The web console api of the Smarter cli's usage reports, mounted at ``/api/web/cli/reports/``.

- :mod:`~smarter.apps.api.web.cli.reports.contract`: their JSON, as Pydantic models, and its committed JSON Schema,
  ``cli-usage.schema.json``;
- :mod:`~smarter.apps.api.web.cli.reports.views`: the views;
- :mod:`~smarter.apps.api.web.cli.reports.urls`: their urls.

The reports are built by :mod:`smarter.apps.api.reports`.
"""
