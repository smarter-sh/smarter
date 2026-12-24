aggregate_charges
====================

``manage.py aggregate_charges`` adds the open :class:`~smarter.apps.core.account.models.Charge` rows into
:class:`~smarter.apps.core.account.models.AggregatedCharges`, one row per resource, charge type and hour, as
Celery Beat's hourly ``aggregate_records`` task does. Budgets read the aggregates, so a charge is counted once, in its
aggregate, after that.

What happens to a charge once it is aggregated depends on whether its request was journaled:

- **A charge with a journal key** (``journal_key``), i.e. one made while the
  :doc:`journal </smarter-framework/smarter-api/smarter-journal>` was on, is kept and marked aggregated
  (``aggregated_at``), so that it is never aggregated twice. The usage reports of
  :doc:`Providers </smarter-resources/provider/reports>` and :doc:`Proxies </smarter-resources/proxy/reports>` read
  it, beside its journal entry, for as long as the journal keeps that entry
  (``SMARTER_PLATFORM_JOURNAL_RETENTION_MONTHS``, 12 months by default). The daily ``prune_journal_entries`` task
  then deletes both.
- **Any other charge** is deleted once it is aggregated.

.. automodule:: smarter.apps.core.account.management.commands.aggregate_charges
    :members:
    :undoc-members:
    :show-inheritance:
