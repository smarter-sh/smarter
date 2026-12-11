Usage Reports
=============

A resource's usage, from the charges of the requests that used it. A request is charged once to each resource that
it used, and, while the :doc:`journal </smarter-framework/smarter-api/smarter-journal>` is on, all of its charges
carry the key of its journal entry (``journal_key``). The usage reports of
:doc:`Providers </smarter-resources/provider/reports>` and :doc:`Proxies </smarter-resources/proxy/reports>` start
from a resource's own charges, and read the user, the account, the Smarter API key and the LLMClient, Proxy or
Guardrail of each one from its siblings, the charges with the same key. Their totals over all time also count the
hourly :class:`~smarter.apps.account.models.AggregatedCharges`. See
:doc:`/smarter-platform/system-administration/costs-and-auditing/cost-accounting`.

.. automodule:: smarter.apps.account.reports
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.account.reports.charges
    :members:
    :undoc-members:
    :show-inheritance:
