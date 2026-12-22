migrations_backfill_journal_charges
===================================

**A one-off data migration**, not part of the platform's normal operation: run it once, on a platform whose journal
holds prompts from before December 10, 2026, to repair their charges.

``manage.py migrations_backfill_journal_charges`` creates the :class:`~smarter.apps.core.account.models.Charge` rows of the prompts
that the :doc:`journal </smarter-framework/smarter-api/smarter-journal>` recorded, but that no usage report can
attribute. The :doc:`Provider's reports </smarter-resources/provider/reports>` say who made each call by joining its
charges on the key of its journal entry, and two kinds of prompt left charges that can't be joined:

- **An LLMClient's prompt** whose charges didn't carry its entry's key. Its charges were
  :doc:`aggregated <aggregate_charges>`, which keeps their totals, and then deleted, which loses who made the call.
- **A prompt sent through the retired prompt passthrough**, ``/api/v1/prompts/passthrough/<provider>/``, which the
  :doc:`Proxy </smarter-resources/smarter-proxy>` replaced. It checked budgets but charged nothing.

Each of their journal entries still holds the provider's response, with its token usage and model. The command
charges each prompt to the resources that the code that serves it charges today, with the entry's key and time, and
prices its tokens with the current LLM prices:

- an LLMClient's prompt to its Provider, the LLMClient, the user who pays for it (the person prompting in the web
  console's workbench, otherwise the LLMClient's owner), that user's account, and the Smarter API key that sent it.
  Its tokens are already in the totals, so its charges are created already aggregated, and only name who made it;
- a passthrough prompt to the Provider, its user, the user's account and the API key. Its tokens were never counted,
  so the next hourly aggregation adds them to the totals and budgets, unless ``--attribution-only`` is given.

It reports what it would create unless ``--apply`` is given, and leaves alone every entry that already has a charge,
so it can run any number of times. ``--since YYYY-MM-DD`` limits it to the prompts of that day on, in UTC. An
LLMClient's entry records the usage of its last completion only, so the tokens of a prompt's earlier tool-call
iterations stay in the report's ``(not attributed)`` row.

.. code-block:: console

    python manage.py migrations_backfill_journal_charges
    python manage.py migrations_backfill_journal_charges --since 2026-12-01 --apply

.. automodule:: smarter.apps.frontoffice.platform_admin.management.commands.migrations_backfill_journal_charges
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.frontoffice.platform_admin.journal_backfill
    :members:
    :undoc-members:
    :show-inheritance:
