Reports
========

A Provider's usage reports: every call that Smarter made to the Provider, with its tokens and cost, per day, week,
month or year, and who made it. For a superuser, they also compare what Smarter recorded with what the provider
itself billed.

What the reports show
---------------------

Every call that Smarter makes to a Provider is counted, whatever made it:

- **an LLMClient's model calls**, when someone prompts it, in the web console or through its deployed api;
- **a Proxy's requests**, forwarded to the Provider. See :doc:`../smarter-proxy`;
- **a Guardrail's own LLM calls**, e.g. an ``llm_judge`` Guardrail's verdict or a ``semantic`` Guardrail's
  embeddings, made while it screens an LLMClient's prompt or a Proxy's request. See :doc:`../smarter-guardrail`.

Nothing is recorded for the reports alone. Each call is charged, as budgets need it to be, once to each resource that
took part in it: the Provider, the LLMClient, Proxy or Guardrail that made it, the user, their account and the Smarter
API key that they sent. While the :doc:`journal </smarter-framework/smarter-api/smarter-journal>` is on, all of a
request's charges carry the key of its journal entry, so the Provider's own charge leads to the others. The report's
rows are the Provider's charges, and their siblings say who made each call. A report has:

- **the totals and periods**: the calls, prompt, completion and total tokens, and cost of each day, week, month or
  year of the range, and of the whole range. ``unpricedRequests`` counts the calls whose model has no LLM price, and
  so cost nothing in the report. See :doc:`/smarter-platform/system-administration/costs-and-auditing/cost-accounting`;
- **the breakdowns**, each costliest first: by **user**, by **account**, by Smarter **API key** (calls without one,
  e.g. from the web console, are grouped as *No API key*), by **model**, and by **source**, the LLMClient, Proxy or
  Guardrail that made the calls, by name;
- **the billing comparison**, for a superuser only. See `Comparing with the provider's billing`_.

Without a ``start`` and an ``end``, a report covers the last 30 days, 12 weeks, 12 months or 5 years, up to today.
Days are UTC days, and weeks start on Monday, as in the Proxy's reports, which share the same periods.

Who sees what
-------------

A user may see a Provider's report if they may read the Provider. Which of its calls they see follows their account,
as in the Proxy's reports (:func:`~smarter.apps.core.account.reports.scope.usage_scope`):

- a superuser sees every account's calls (scope ``all``), and the billing comparison;
- an account's admin sees the calls of every user and API key of their account (scope ``account``);
- any other user sees only their own calls (scope ``own``).

The built-in Providers are shared by every account, so no account ever sees another account's users or keys.

A superuser's report, without a user or API key filter, counts every charge that the Provider ever had, from the hourly
aggregated charges too, as budgets do: calls made while the journal was off, and calls older than the journal's
retention, are in its totals and periods, though no breakdown can name who made them. Its users breakdown shows them
as one row, ``(not attributed)``, so that its users always add up to its totals. Every other report, and every
breakdown, counts the journaled calls, whose charges are kept as long as their journal entries,
``SMARTER_PLATFORM_JOURNAL_RETENTION_MONTHS`` months, 12 by default. While the journal is off, those superuser totals
are all that the reports have.

The journal keeps each prompt's response, with the provider's token usage, so the charges of journaled prompts that
can't be linked to their entries can be created again from it:
:doc:`migrations_backfill_journal_charges </smarter-resources/account/commands/migrations_backfill_journal_charges>`. A model's verification
checks, which call the provider with the Provider's own API key, are charged to the Provider alone, so they are in its
totals, and in the ``(not attributed)`` row.

The web console api
-------------------

``GET /api/web/provider/reports/usage/<provider id>/`` answers a report, with the query string's ``granularity``
(``day``, ``week``, ``month`` or ``year``), ``start`` and ``end`` (``YYYY-MM-DD``), ``user`` (a user profile id) and
``apiKey`` (a key id, or ``none``), each optional. It answers 400 for an invalid query, and 404 for a Provider that the
user may not read. Its JSON is camelCase, and its JSON Schema is ``provider-usage.schema.json``, beside the contract's
module, which ``make provider-usage-contract`` writes (``manage.py export_provider_usage_schema``, in the
``smarter-api`` container) and from which the web console generates its TypeScript types. A test fails when the
committed schema is out of date.

Model costs
-----------

The Reports page's **Model costs** subject compares the models of every Provider: one row per Provider and model, the
costliest first, with its calls, tokens, cost, share of the total, and the average cost of a million of its tokens,
over a range of days, the last 30 by default, and the cost of each day, week or month as a chart. It is where to look
before changing an LLMClient's model. Open a model for its price, and its usage over time and by account, user and
source. Its rows are the Providers' charges, so a model has the same calls here as in its Provider's report.

A model without an LLM price is listed first, under **Unpriced models**, with its calls and tokens: those calls cost
nothing in any report, and a budget that limits cost doesn't see them. A superuser sets the price from there. A price
applies to the calls that are made after it, so a model that has a price now may still have unpriced calls.

A model is named as its calls were charged: an LLMClient's by the model that it is configured with, and a Proxy's by
the one that the provider answered, which may be a dated release, e.g. ``gpt-4o-mini-2024-07-18``. The two are separate
rows. Who sees which calls is the same as in a Provider's report, above.

``GET /api/web/provider/reports/model-costs/`` answers the report, with the query string's ``granularity``, ``start``
and ``end``, each optional, and ``GET /api/web/provider/reports/model-costs/model/`` one model, which the query string's
``provider`` (an id) and ``model`` name. Both are in ``provider-usage.schema.json``.

Comparing with the provider's billing
-------------------------------------

A provider bills its whole organization: every key and every project, including usage that never went through
Smarter, such as a developer's own key or a test suite. A superuser's report puts the two side by side, as its
``billing``: what the provider billed over the range, what Smarter recorded, and the difference, ``unrecordedCost``,
billed minus recorded. In the web console, each of a superuser's usage reports states the provider's bill under its
totals, and the **Provider billing** report breaks it down. Smarter reads the provider's own cost and usage apis for it:

- **OpenAI**: the organization's Costs and Usage apis, with an OpenAI organization **Admin key**;
- **Anthropic**: the Admin API's cost and usage reports, with an Anthropic **Admin API key** (``sk-ant-admin...``).

An admin key is not an API key: it is created in the provider organization's settings, and it can read these apis but
can't call a model. Which provider's api is read follows the Provider's API host, or its name when it has no base URL.
Other providers publish no such api, and their billing is ``unsupported``.

To turn the comparison on, create a :doc:`Secret <../smarter-secret>` named ``<provider name>_admin_api_key``, e.g.
``openai_admin_api_key`` or ``anthropic_admin_api_key``, owned by the Provider's owner, that holds the provider's
admin key. The built-in Providers belong to the Smarter admin, so their Secrets are the Smarter admin's too, e.g.
from the platform's bootstrap secrets: a file, or a ``bootstrapSecrets`` value of the Helm chart, named
``openai_admin_api_key``. ``make bootstrap-secrets`` writes those files from ``SMARTER_APP_PROVIDER_OPENAI_ADMIN_API_KEY``
and ``SMARTER_APP_PROVIDER_ANTHROPIC_ADMIN_API_KEY``, and the deploy workflow passes the repository's
``OPENAI_ADMIN_API_KEY`` and ``ANTHROPIC_ADMIN_API_KEY`` secrets to the chart. ``manage.py initialize_platform`` creates
the Secrets, and its summary of missing API keys lists an admin key that isn't set. Without the Secret, the billing's
status is ``not_configured``, and its message names the Secret to create.

With it, the billing has:

- ``billedCost``, ``recordedCost`` and ``unrecordedCost``, in USD;
- the cost of each day, of each of the provider's line items (e.g. a model's input tokens), and of each project or
  workspace;
- every API key of the provider's organization that was used over the range, with its name, its redacted form
  (``hint``), its project, its requests and tokens, and ``isPlatformKey``, which marks the key that Smarter itself
  calls the Provider with, recognized by its redacted form. Smarter knows that key when it is the Provider's
  production key, the environment variable ``<PROVIDER NAME>_API_KEY``; otherwise no key is marked.

The provider's answers are cached for 15 minutes: providers report costs hours late, so a fresher read adds nothing.
A failure is never cached. When the provider refuses or fails, the billing's status is ``error``, with the reason,
and the rest of the report is unaffected. The admin key is read from its Secret only to call the provider: it is
never part of a cache key, a log entry or the report.

Technical reference
-------------------

The report
~~~~~~~~~~

.. automodule:: smarter.apps.backoffice.provider.reports
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.provider.reports.usage
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.provider.reports.model_costs
    :members:
    :undoc-members:
    :show-inheritance:

The web console api
~~~~~~~~~~~~~~~~~~~

.. automodule:: smarter.apps.backoffice.provider.api.web.reports
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.provider.api.web.reports.usage
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.provider.api.web.reports.model_costs
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.provider.api.web.reports.urls
    :members:
    :undoc-members:
    :show-inheritance:

The contract
~~~~~~~~~~~~

The report's Pydantic models, whose JSON Schema, ``provider-usage.schema.json``, the web console generates its
TypeScript types from.

.. automodule:: smarter.apps.backoffice.provider.api.web.reports.usage_contract
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.provider.management.commands.export_provider_usage_schema
    :members:
    :undoc-members:
    :show-inheritance:

The provider's billing
~~~~~~~~~~~~~~~~~~~~~~

.. automodule:: smarter.apps.backoffice.provider.billing
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.provider.billing.base
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.provider.billing.openai_costs
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.provider.billing.anthropic_costs
    :members:
    :undoc-members:
    :show-inheritance:

Shared with every usage report
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

- :doc:`../account/reports`: a resource's charges, and their siblings.
- :doc:`/smarter-framework/developer-reference/lib/reports`: periods, scopes and the contracts' base model.
