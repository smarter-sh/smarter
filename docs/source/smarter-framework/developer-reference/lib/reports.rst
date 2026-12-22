Usage Reports Library
=====================

The building blocks that every resource's usage reports share: the reports of
:doc:`Providers </smarter-resources/provider/reports>` and of :doc:`Proxies </smarter-resources/proxy/reports>`
group their records into the same days, weeks, months and years, in UTC, default to the same ranges, show each user
the same share of the records, filter and page their journal entries the same way, and build their JSON from the same
base model. Every other resource's reports are built by the common report engine, below. A resource's reports are mounted under
``/api/web/<app>/reports/``. The charges that they read, and their siblings, are
:doc:`/smarter-resources/account/reports`.

.. automodule:: smarter.lib.reports
    :members:
    :undoc-members:
    :show-inheritance:

Periods
-------

.. automodule:: smarter.lib.reports.periods
    :members:
    :undoc-members:
    :show-inheritance:

Scope
-----

.. automodule:: smarter.lib.reports.scope
    :members:
    :undoc-members:
    :show-inheritance:

Entries
-------

.. automodule:: smarter.lib.reports.entries
    :members:
    :undoc-members:
    :show-inheritance:

Contract
--------

.. automodule:: smarter.lib.reports.contract
    :members:
    :undoc-members:
    :show-inheritance:

Constants
---------

.. automodule:: smarter.lib.reports.const
    :members:
    :undoc-members:
    :show-inheritance:

The common report engine
------------------------

The usage reports of LLMClients, Smarter API keys, Custom Domains, LLM tools, Extensions and MCP Clients:
:doc:`/smarter-platform/system-administration/costs-and-auditing/usage-reports`. Each of those apps declares its
kind of resource, a :class:`~smarter.lib.reports.engine.usage.ResourceReportKind`, in its own ``reports`` package,
and subclasses the engine's three views with it in its ``api/web/reports`` package; the engine builds the reports.
To report on a new kind of resource, copy one of those two packages, e.g. ``smarter.apps.backoffice.mcpclient.reports`` and
``smarter.apps.backoffice.mcpclient.api.web.reports``, and mount its urls under the app's ``reports/`` path.

.. automodule:: smarter.lib.reports.engine
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.lib.reports.engine.usage
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.lib.reports.engine.resources
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.lib.reports.engine.views
    :members:
    :undoc-members:
    :show-inheritance:

The engine's contract
~~~~~~~~~~~~~~~~~~~~~

The reports' Pydantic models, whose JSON Schema, ``resource-usage.schema.json``, the web console generates its
TypeScript types from. ``make resource-usage-contract`` writes it, with the ``export_resource_usage_schema``
management command, and a test fails while the committed file is out of date.

.. automodule:: smarter.lib.reports.engine.contract
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.core.account.management.commands.export_resource_usage_schema
    :members:
    :undoc-members:
    :show-inheritance:
