Reports
========

The cli's activity reports: :doc:`/smarter-platform/system-administration/costs-and-auditing/usage-reports`, "CLI
activity". They read the journal's entries with the helpers of :doc:`/smarter-framework/developer-reference/lib/reports`,
and name the resources that the commands were sent to with the common report engine's
:func:`~smarter.apps.core.account.reports.engine.resources.resolve_resources`.

.. automodule:: smarter.apps.backoffice.api.reports
   :members:
   :undoc-members:
   :show-inheritance:

.. automodule:: smarter.apps.backoffice.api.reports.usage
   :members:
   :undoc-members:
   :show-inheritance:

.. automodule:: smarter.apps.backoffice.api.reports.history
   :members:
   :undoc-members:
   :show-inheritance:

The web console api
-------------------

.. automodule:: smarter.apps.backoffice.api.web.cli.reports.views
   :members:
   :undoc-members:
   :show-inheritance:

.. automodule:: smarter.apps.backoffice.api.web.cli.reports.urls
   :members:
   :undoc-members:
   :show-inheritance:

.. automodule:: smarter.apps.backoffice.api.web.cli.urls
   :members:
   :undoc-members:
   :show-inheritance:

The contract
------------

The reports' Pydantic models, whose JSON Schema, ``cli-usage.schema.json``, ``make cli-usage-contract`` writes with the
``export_cli_usage_schema`` management command. A test fails while the committed file is out of date.

.. automodule:: smarter.apps.backoffice.api.web.cli.reports.contract
   :members:
   :undoc-members:
   :show-inheritance:
