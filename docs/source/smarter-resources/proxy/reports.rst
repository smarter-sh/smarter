Reports
=======

A Proxy's usage reports: the trend and detail of its requests, tokens, cost and errors, by
period, user and API key. See `Usage Reports <../smarter-proxy.html#usage-reports>`_.

The reports are built from :class:`~smarter.apps.proxy.models.ProxyRequestRecord`, one row per
request, which :func:`~smarter.apps.proxy.tasks.reports.usage.record_proxy_request` writes.

.. automodule:: smarter.apps.proxy.reports
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.proxy.reports.usage
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.proxy.reports.history
    :members:
    :undoc-members:
    :show-inheritance:

Month-end reports
-----------------

The month's usage of every Proxy, emailed as one PDF to each Proxy report distribution list on
the 1st of each month. See `Month-End Reports <../smarter-proxy.html#month-end-reports>`_.

.. automodule:: smarter.apps.proxy.reports.month_end
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.proxy.reports.month_end_pdf
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.proxy.reports.month_end_delivery
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.proxy.management.commands.send_month_end_reports
    :members:
    :undoc-members:
    :show-inheritance:

The web console api
-------------------

``GET /api/web/proxy/usage/<proxy id>/`` answers a report, as the Proxy's **Reports** tab asks
for it, and ``GET /api/web/proxy/history/<proxy id>/`` a page of its **History** tab.

.. automodule:: smarter.apps.proxy.api.web.reports
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.proxy.api.web.reports.usage
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.proxy.api.web.reports.history
    :members:
    :undoc-members:
    :show-inheritance:

The contract
------------

The report's Pydantic models, whose JSON Schema, ``proxy-usage.schema.json``, the web console
generates its TypeScript types from.

.. automodule:: smarter.apps.proxy.api.web.reports.usage_contract
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.proxy.management.commands.export_proxy_usage_schema
    :members:
    :undoc-members:
    :show-inheritance:
