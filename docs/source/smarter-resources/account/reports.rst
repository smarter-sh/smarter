Usage Reports
=============

A resource's usage, from the charges of the requests that used it. A request is charged once to each resource that
it used, and, while the :doc:`journal </smarter-framework/smarter-api/smarter-journal>` is on, all of its charges
carry the key of its journal entry (``journal_key``). The usage reports of
:doc:`Providers </smarter-resources/provider/reports>` and :doc:`Proxies </smarter-resources/proxy/reports>` start
from a resource's own charges, and read the user, the account, the Smarter API key and the LLMClient, Proxy or
Guardrail of each one from its siblings, the charges with the same key. Their totals over all time also count the
hourly :class:`~smarter.apps.core.account.models.AggregatedCharges`. See
:doc:`/smarter-platform/system-administration/costs-and-auditing/cost-accounting`.

.. automodule:: smarter.apps.core.account.reports
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.core.account.reports.charges
    :members:
    :undoc-members:
    :show-inheritance:

Account reports
---------------

The Reports page's **Accounts** and **Users** subjects: the account summary, one row per account with its users and
its usage in a month; an account's detail, with its attributes, resource counts, recent activity and usage by
month; the user list, banded by account, with each user's last sign-in, status and lifetime usage; and
a user's detail, with their usage by month and the resources that they own. Its **Class progress** subject reads an
account as a class, with one row per student, and has a page for each student. The **Budgets** and **Credentials**
subjects list every budget's spending in its last billing periods, and every Secret and Smarter API key. The
**Latency** subject reports how long requests took, and the slowest of them, and the **Errors** subject those that
failed, and why. See
:doc:`/smarter-platform/system-administration/costs-and-auditing/usage-reports`.

.. automodule:: smarter.apps.backoffice.console.reports.accounts
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.core.account.reports.users
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.console.reports.progress
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.core.account.reports.budgets
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.core.drf.reports.credentials
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.console.reports.latency
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.console.reports.errors
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.core.account.api.web.reports.contract
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.console.api.web.reports.views
    :members:
    :undoc-members:
    :show-inheritance:

Who may see which records
-------------------------

.. automodule:: smarter.apps.core.account.reports.scope
    :members:
    :undoc-members:
    :show-inheritance:

The journal entries of a report
-------------------------------

.. automodule:: smarter.apps.core.account.reports.entries
    :members:
    :undoc-members:
    :show-inheritance:

The common report engine
------------------------

The usage reports of LLMClients, Smarter API keys, Custom Domains, LLM tools, Extensions and MCP Clients:
:doc:`/smarter-platform/system-administration/costs-and-auditing/usage-reports`. Each of those apps declares its
kind of resource, a :class:`~smarter.apps.core.account.reports.engine.usage.ResourceReportKind`, in its own ``reports`` package,
and subclasses the engine's three views with it in its ``api/web/reports`` package; the engine builds the reports.
To report on a new kind of resource, copy one of those two packages, e.g. ``smarter.apps.backoffice.mcpclient.reports`` and
``smarter.apps.backoffice.mcpclient.api.web.reports``, and mount its urls under the app's ``reports/`` path. The engine's
JSON is :mod:`smarter.lib.reports.engine.contract` (see :doc:`/smarter-framework/developer-reference/lib/reports`).

.. automodule:: smarter.apps.core.account.reports.engine
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.core.account.reports.engine.usage
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.core.account.reports.engine.resources
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.core.account.reports.engine.views
    :members:
    :undoc-members:
    :show-inheritance:
