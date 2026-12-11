Usage Reports Library
=====================

The building blocks that every resource's usage reports share: the reports of
:doc:`Providers </smarter-resources/provider/reports>` and of :doc:`Proxies </smarter-resources/proxy/reports>`
group their records into the same days, weeks, months and years, in UTC, default to the same ranges, show each user
the same share of the records, and build their JSON from the same base model. A resource's reports are mounted under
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
