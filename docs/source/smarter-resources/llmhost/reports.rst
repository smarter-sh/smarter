Reports
=======

What LLMHosts did over a range of days, and what their nodes cost: see
:doc:`/smarter-platform/system-administration/costs-and-auditing/usage-reports`. The report is built from the
LLMHostEvent rows and the LLMHostComputes' hourly charges, not by the common report engine of
:doc:`/smarter-framework/developer-reference/lib/reports`, which counts LLM calls and requests.

.. automodule:: smarter.apps.llmhost.reports
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.llmhost.reports.hosts
    :members:
    :undoc-members:
    :show-inheritance:

The web console api
-------------------

.. automodule:: smarter.apps.llmhost.api.web.reports
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.llmhost.api.web.reports.contract
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.llmhost.api.web.reports.views
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.llmhost.api.web.reports.urls
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.llmhost.management.commands.export_llmhost_reports_schema
    :members:
    :undoc-members:
    :show-inheritance:
