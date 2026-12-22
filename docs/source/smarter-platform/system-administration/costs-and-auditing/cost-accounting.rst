Cost Accounting
===============

Smarter's asynchronous workers persist detailed cost accounting information for all external service requests and responses.
This information can be used for billing, cost analysis, and budgeting purposes. Specifically, Smarter
tracks the following cost metrics:

.. raw:: html

   <img src="https://cdn.smarter.sh/images/smarter-account-charges.png"
        style="width: 100%; height: auto; display: block; margin: 0 0 1.5em 0; border-radius: 0;"
        alt="Smarter Account Charges"/>


.. list-table:: Example Record
   :header-rows: 1

   * - Field
     - Value
   * - ID
     - Smarter record identifier. ex 1658
   * - Created at
     - Smarter record create data. eg Nov. 27, 2025, 1:46 a.m.
   * - Updated at
     - Smarter record update date. eg Nov. 27, 2025, 1:46 a.m.
   * - Account
     - The Smarter account number. eg 3141-5926-5359 - Smarter
   * - User
     - The Smarter user identifier. eg mcdaniel
   * - Session key
     - The Smarter session key for the chat session. Use this to aggregate charges for a single chat session (conversation) eg 224a6a9fdc383a48c9e28357dad55c97defcaa2468ba4fb9abfd58d6b775bb16
   * - Provider
     - The LLM Provider. eg OpenAI
   * - Charge type
     - Smarter internal charge category. Values: Prompt Completion, Plugin, Tool
   * - Prompt tokens
     - The number of tokens in the prompt, for external billing purposes. eg 455
   * - Completion tokens
     - The number of tokens in the completion, for external billing purposes. eg 154
   * - Total tokens
     - The total number of tokens, for external billing purposes. eg 609
   * - Model
     - The Provider LLM model used for the request. eg gpt-6-luna
   * - Reference
     - External provider billing reference. eg fp_b547601dbd
   * - Journal key
     - The key of the :doc:`journal </smarter-framework/smarter-api/smarter-journal>` entry of the request that
       made the charge, or empty while the journal is off. A request is charged once to each resource that it used,
       e.g. its LLMClient or Proxy, its Provider, the user, their account and their Smarter API key, and all of
       those charges share the key.
   * - Aggregated at
     - When the charge was added to its hourly aggregate, if it is kept after that.

Every hour, Celery Beat adds the open charges into ``AggregatedCharges``, one row per resource, charge type
and hour, which budgets read. A charge without a journal key is then deleted. A charge with one is kept,
marked aggregated, so that it is counted once, for as long as the journal keeps its entry
(``SMARTER_PLATFORM_JOURNAL_RETENTION_MONTHS``, 12 months by default): the usage reports of
:doc:`Providers </smarter-resources/provider/reports>` and :doc:`Proxies </smarter-resources/proxy/reports>` join
the two, to say who made each call, with which key, through which LLMClient, Proxy or Guardrail. The daily
``prune_journal_entries`` task deletes them together. When a month ends, its hourly rows are rolled up into one row
per day. See
:doc:`/smarter-resources/account/commands/aggregate_charges`.

Every user can read their own token usage, the series that the web console's dashboard charts, with
an api key: ``GET /api/v1/accounts/usage/?periodicity=24_hours`` returns the tokens and cost of their
LLM requests, one point per hour, day or month (``12_hours``, ``24_hours``, ``7_days``, ``1_month``
or ``1_year``), oldest first, as the Smarter SDKs do.

An example of a custom SQL query to aggregate token usage by session for a given month is shown below. Other
Django models associated with cost accounting include: `LLMClientRequests`, `PluginSelectorHistory`, and `Chat`.

.. code-block:: sql

    USE smarter_platform_prod;

    SELECT  session_key,
            SUM(prompt_tokens) as prompt_tokens,
            SUM(completion_tokens) as completion_tokens,
            SUM(total_tokens) as total_tokens
    FROM    account_charge
    WHERE   MONTH(created_at) = 11 AND
            YEAR(created_at) = 2025
    GROUP BY session_key

Pricing
-------

Each charge has a ``total_cost``, in USD, that budgets which measure cost compare to their limits.

- **LLM tokens** are priced with the :doc:`LLMPrices </smarter-resources/account/models/llm_prices>`
  model. A price is the cost in **USD per million tokens**, markup included, of a combination of
  charge type (``completion``, ``plugin`` or ``tool``), provider and model:

  .. code-block:: python

      from decimal import Decimal
      from smarter.apps.core.account.models import ChargeTypes, LLMPrices

      LLMPrices.objects.create(
          charge_type=ChargeTypes.PROMPT_COMPLETION.value,
          provider="openai",
          model="gpt-6-luna",
          price=Decimal("0.60"),  # USD per million tokens
      )

      LLMPrices.cost_of(ChargeTypes.PROMPT_COMPLETION.value, "openai", "gpt-6-luna", total_tokens=200_000)
      # Decimal('0.12')

  When the price has the provider's own input and output prices, as the catalog's and the price
  checker's do, and the call's prompt and completion tokens are known, each kind of token is priced
  at its own price, as the provider bills them: prompt tokens at the input price, completion tokens
  at the output price. Otherwise every token is priced at the blended ``price``, as in the example
  above.

  The provider is matched without regard to case. A provider answers a request for e.g.
  ``gpt-4o-mini`` with the name of the dated release that served it, ``gpt-4o-mini-2024-07-18``,
  and a Proxy's calls are charged with that name, so a dated release that has no price of its own
  has its base model's. A charge whose charge type, provider and model
  have no price costs nothing, so budgets that measure cost do not see it until a price is added.
  Prices are not applied retroactively.

  A new platform starts with the prices of the built-in providers' default models, e.g. OpenAI's
  gpt-6-luna and Anthropic's claude-sonnet-4-6, from the price catalog
  ``smarter/apps/core/account/data/llm_prices.yaml``, which ``manage.py initialize_llm_prices`` loads,
  and ``initialize_platform`` runs. The catalog records each model's input and output price, as its
  provider publishes it, with the page that published it, and stores one blended price, of three
  input tokens to one output token: ``(3 × input + output) / 4``, for calls whose tokens are not split. Each model is priced for
  completion, plugin and tool charges alike. The catalog only starts a platform's prices, and
  never changes one that exists: the prices live in the database.

  Every week, the **Smarter LLM Price Checker** keeps them up to date. It is a staff-only LLMClient
  of the Smarter account, ``smarter_llm_price_checker``, from the example manifests, which Celery
  Beat prompts through :doc:`llm_price_checker </smarter-resources/account/llm_price_checker>`.
  The platform fetches each price's ``source_url``, the provider's pricing page, and gives the
  page to the LLMClient, which answers with each model's standard input and output price. The
  platform checks each answer again before it applies it. Both prices must be dollar amounts that
  are written on the page, and the new blended price may differ from the current one by at most a
  factor of three. A price that fails a check is logged and kept, and checked again the next week.
  Each price records who set it (``source``: the catalog, the checker, or a person), its input and
  output prices, and when it was last checked. The waffle switch ``enable_llm_price_checker``
  turns the checker off.

  Set your own prices, and those of other models, in the Django admin's LLM prices, without
  markup or with yours. A price that you change there becomes yours, and the checker never
  changes it. To hand a price back to the checker, choose its source, *Smarter LLM Price Checker*,
  and give it the provider's pricing page. On Kubernetes, with the egress proxy enforcing its
  allowlist, the Helm chart's ``egressProxy.allowedDomains`` lists the catalog's pricing pages; add
  the host of any other page you give the checker, or it can't fetch it.

- **LLMHost compute** is charged hourly, by Celery Beat, at the compute's ``price_per_hour`` for
  each of its ready nodes. A compute without a price is not charged.

Budgets
-------

A Budget is a set of spending limits, which is enforced on each of the resources that it is attached
to. A budget can be attached to anything that has a record locator, for example a user, an account,
an LLMClient, a Provider, a Proxy, an LLMHostCompute, a plugin, a connection or an MCPClient. A charge
is created for each resource that took part in a request, so a budget sees its resource's share of
the spending. Each model call is charged once, as a completion, to its provider, its LLMClient, its
user and their account. The user is the LLMClient's owner, whoever chats with it once it is deployed,
except in the web console's workbench, where the person who is prompting is the user, and their own
budgets apply. A Proxy's request is charged, as a completion, to the Proxy, its Provider, the caller, their account and the Smarter
API key that they sent. A guardrail's own LLM call, e.g. an LLM judge's, is charged as a completion to the
Guardrail, the Provider that it called, the LLMClient or Proxy whose request it screened, and that request's user,
account and API key, so budgets count it too. When the model calls a plugin or an MCP server's tool, that call's tokens are
also charged, as a plugin or tool charge, to the plugin and its connection, or to the MCPClient, and
to nothing else, so that no resource counts the same tokens twice.

.. figure:: /_static/prompt-charges.svg
   :alt: One call to the LLM is charged to five things: the Provider, the LLMClient, the user who owns it, their account,
         and the API key, if one was used. A plugin's tokens are charged to the plugin and its connection, and an MCP
         server's tool to the MCPClient. Before the next prompt, the budgets are checked in the same order. The
         Provider's and the LLMClient's have money left, but the user's is used up, so the LLM isn't called, and the
         account's and the API key's aren't checked. A budget that only warns never stops a prompt.
   :width: 100%

   What a prompt to an LLMClient is charged to, and how a used-up budget stops the next one.

.. list-table:: Budget settings
   :header-rows: 1

   * - Setting
     - Meaning
   * - unit
     - What the limits measure: ``cost``, in USD, or ``tokens``.
   * - period
     - The billing period of the periodic limit: ``hour``, ``day``, ``week`` (from Monday) or ``month``.
   * - periodicLimit
     - The most that may be spent in a billing period. 0 means no limit.
   * - absoluteLimit
     - The most that may be spent in total, from when the budget was attached. 0 means no limit.
   * - duration
     - The number of billing periods, from when the budget was attached, after which the budget
       no longer applies to the resource. 0 means it always applies.
   * - action
     - ``block`` further charges when a limit is reached, or ``warn`` only.
   * - warningThreshold
     - The percentage of a limit at which the ``budget_warning`` signal is sent, once per billing period.
   * - message
     - What people are told when the budget blocks their request. Defaults to a description of the limit.

Budgets are managed by superusers, with a Budget manifest. ``spec.resources`` lists the resources that
the budget is enforced on, by kind and name, or by record locator. It is declarative: applying the
manifest again detaches the budget from the resources that are no longer listed.

.. literalinclude:: ../../../example-manifests/budget.yaml
   :language: yaml

.. code-block:: console

    smarter apply -f budget.yaml
    smarter describe budget student_monthly_allowance
    smarter get budgets

Enforcement
~~~~~~~~~~~

- A budget is evaluated each time a charge is created for one of its resources, and hourly by Celery
  Beat. When spending reaches a limit, the resource is locked: further requests that would be
  charged to it are refused.
- A lock for the periodic limit ends with the billing period. A lock for the absolute limit lasts
  until the budget is raised, detached or deleted. A budget whose duration has ended no longer applies,
  and removes its lock.
- An LLMClient's chat answers a refused prompt with the budget's message, without calling the LLM.
  A plugin or MCP server that is over budget is not called, and the LLM is told why. The Proxy, the
  prompt passthrough, vectorsearch and orchestrator APIs answer ``402 Payment Required``. An LLMHost
  is not launched while its compute, owner or account is over budget; nodes that are already running
  are not removed.
- Charges are created asynchronously, by Celery, so a request may go slightly over a limit before
  the lock takes effect.
- The ``budget_warning``, ``budget_exceeded`` and ``budget_released`` signals of
  :doc:`smarter.apps.core.account.signals </smarter-resources/account/signals>` can be used for notifications.

Budget versus actual
~~~~~~~~~~~~~~~~~~~~

- The web console's dashboard has a **Budget vs Actual** chart of the budgets that probably interest
  the user. A user sees the budget that they are subject to themselves, and no chart at all when no
  budget applies to them. A staff user chooses among their account's budgets, listed first, and those
  of their account's users with spending against them in the last 30 days. A superuser chooses among
  the budgets of every resource, e.g. an account, a provider or a proxy, with spending against them in
  the last 30 days: over time there are many accounts, and most are idle. The list puts the budgets
  that have used the most of their limit first, and shows at most ten. It leaves out plugins' budgets,
  which are details of the LLMClients that call them; the **Budgets** page still lists them.
- The **Budgets** page of the web console lists the budgets, with each resource's spending this
  billing period and in total, and a chart of its last 12 billing periods.
- The dashboard API returns the same data, as JSON: ``POST /api/web/dashboard/budgets/`` for the status of
  each budget, ``POST /api/web/dashboard/budgets/chart/`` for those that the chart offers, with the kind
  and name of each resource, and ``POST /api/web/dashboard/budgets/<record locator>/series/?periods=12``
  for a resource's budget versus actual spending of each billing period.

Users see the budgets attached to themselves and to the resources they own. Staff also see those of
their account, its members and their resources. Superusers see every budget.
