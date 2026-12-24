Reports
========

The reports of what Guardrails caught, and of what awaits review: see
:doc:`/smarter-platform/system-administration/costs-and-auditing/usage-reports`. They are built from the
GuardrailEvent rows, not by the common report engine of
:doc:`/smarter-framework/developer-reference/lib/reports`, which counts charges and journal entries: a ``regex`` or
``keyword`` Guardrail has neither.

.. automodule:: smarter.apps.backoffice.guardrail.reports.events
    :members:
    :undoc-members:
    :show-inheritance:

The web console api
-------------------

.. automodule:: smarter.apps.backoffice.guardrail.api.web.reports.contract
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.guardrail.api.web.reports.views
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.guardrail.api.web.reports.urls
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.guardrail.management.commands.export_guardrail_reports_schema
    :members:
    :undoc-members:
    :show-inheritance:
