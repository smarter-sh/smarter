Reports
========

A Proxy's usage reports: the trend and detail of its requests, tokens, cost and errors, by
period, user and API key. See `Usage Reports <../smarter-proxy.html#usage-reports>`_.

Nothing is recorded for the reports alone. The requests, their statuses, who sent them and with which Smarter API
key are the Proxy's :class:`~smarter.apps.core.journal.models.SAMJournal` entries, whose ``resource_locator`` is the
Proxy's. The tokens and their cost are the Proxy's :class:`~smarter.apps.core.account.models.Charge` rows, its guardrails'
LLM calls included, which carry the key of their request's journal entry (``journal_key``). See
:doc:`../account/reports` for the charges' side, and :doc:`/smarter-framework/smarter-api/smarter-journal` for the
journal's. The periods and scopes are shared with the Provider's reports: :doc:`/smarter-framework/developer-reference/lib/reports`.

.. automodule:: smarter.apps.backoffice.proxy.reports
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.proxy.reports.usage
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.proxy.reports.history
    :members:
    :undoc-members:
    :show-inheritance:

Month-end reports
-----------------

The month's usage of every Proxy, emailed as one PDF to each Proxy report distribution list on
the 1st of each month. See `Month-End Reports <../smarter-proxy.html#month-end-reports>`_.

.. automodule:: smarter.apps.backoffice.proxy.reports.month_end
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.proxy.reports.month_end_pdf
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.proxy.reports.month_end_delivery
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.proxy.management.commands.send_month_end_reports
    :members:
    :undoc-members:
    :show-inheritance:

The web console api
-------------------

``GET /api/web/proxy/reports/usage/<proxy id>/`` answers a report, as the Proxy's **Reports** tab asks
for it, and ``GET /api/web/proxy/reports/history/<proxy id>/`` a page of its **History** tab.

.. automodule:: smarter.apps.backoffice.proxy.api.web.reports
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.proxy.api.web.reports.usage
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.proxy.api.web.reports.history
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.proxy.api.web.reports.urls
    :members:
    :undoc-members:
    :show-inheritance:

The contract
------------

The report's Pydantic models, whose JSON Schema, ``proxy-usage.schema.json``, the web console
generates its TypeScript types from.

.. automodule:: smarter.apps.backoffice.proxy.api.web.reports.usage_contract
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.proxy.management.commands.export_proxy_usage_schema
    :members:
    :undoc-members:
    :show-inheritance:
