Usage Reports Library
=====================

The building blocks that every resource's usage reports share, and that depend on no app: the reports of
:doc:`Providers </smarter-resources/provider/reports>` and of :doc:`Proxies </smarter-resources/proxy/reports>`
group their records into the same days, weeks, months and years, in UTC, default to the same ranges, and build their
JSON from the same base model. A resource's reports are mounted under ``/api/web/<app>/reports/``. Who may see which
records, the journal entries of a report, the charges that the reports read, and the common report engine, which
builds every other resource's reports, read the accounts, so they are the account app's:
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

The common report engine's contract
-----------------------------------

The common report engine (see :doc:`/smarter-resources/account/reports`) builds its reports' JSON from these
Pydantic models, whose JSON Schema, ``resource-usage.schema.json``, the web console generates its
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
