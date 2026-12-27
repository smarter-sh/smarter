"""
The web console's api of the usage reports of an LLM tool (a plugin) or an Extension.

The reports are a summary, a usage report and a history.

- :mod:`~smarter.apps.backoffice.llmtool.api.web.reports.views`: the views, subclasses of
  :mod:`smarter.apps.core.account.reports.engine.views`.
- :mod:`~smarter.apps.backoffice.llmtool.api.web.reports.urls`: their urls, under ``/api/web/llmtool/reports/``.

Their JSON is :mod:`smarter.lib.reports.engine.contract`.
"""
