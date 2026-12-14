Smarter Budget
=====================

Overview
--------

A Smarter Budget is a set of spending limits, in USD or in tokens, per hour, day, week or month,
and in total. It is enforced on each of the resources that it is attached to: a user, an
:doc:`Account <smarter-account>`, an :doc:`LLMClient <smarter-llmclient>`, a
:doc:`Provider <smarter-provider>`, a :doc:`Proxy <smarter-proxy>`, an
:doc:`LLMHost <smarter-llmhost>` compute, a :doc:`Plugin <smarter-llmtool>`, a
:doc:`Connection <smarter-connection>`, an :doc:`MCPClient <smarter-mcpclient>`, an
:doc:`API key <smarter-authtoken>`, and more.

When a resource's spending reaches a limit, Smarter refuses further requests that would be
charged to it, until the billing period renews or the budget is raised. An LLMClient's chat
answers with the budget's message instead of calling the LLM, and the Proxy and APIs answer
``402 Payment Required``. A budget can optionally also only warn, sending a signal instead
of refusing.

Budgets are managed by superusers, with Budget manifests. ``spec.resources`` lists the resources
that the budget is enforced on, by kind and name:

.. literalinclude:: /_example-manifests/smarter/budgets/student-monthly-allowance.yaml
   :language: yaml
   :caption: Example Budget Manifest

From `budgets/student-monthly-allowance.yaml <https://github.com/smarter-sh/example-manifests/blob/main/smarter/budgets/student-monthly-allowance.yaml>`__ in the :doc:`example manifests repository </smarter-framework/smarter-manifests/example-manifests>`.

The web console's **Budgets** page, and the dashboard's **Budget vs Actual** chart, show each
resource's spending against its budget. The Reports page's **Budgets** subject also shows which budgets were overrun in
their last billing periods: see :doc:`/smarter-platform/system-administration/costs-and-auditing/usage-reports`.

Several budgets apply to each prompt at once. The **Budgets** tab of the Prompt Engineer's Workbench, and of a Proxy's
detail, shows the ones that a prompt must fit in, and which of them runs out first.

A budget can also be attached to an API key, as ``kind: SmarterAuthToken`` in ``spec.resources``,
or in the web console: in a Proxy's **API Keys** tab, or in an API key's **Usage & Budgets** tab,
which show the key's spending against each of its budgets. Every charge of a request made with
the key, through a Proxy or an LLMClient's chat, counts against it.

.. note::

   Budgets are included in v0.16.0 and later. ``manage.py initialize_platform`` creates a
   catalogue of built-in budgets, detached, which superusers can attach to resources.

.. seealso::

   - :doc:`Cost Accounting <../smarter-platform/system-administration/costs-and-auditing/cost-accounting>`: pricing, and how budgets are enforced.
   - :doc:`Budget example manifests <account/sam/example-manifests/budget>`

Technical Reference
-------------------

.. toctree::
   :maxdepth: 1

   account/models/budget
   account/sam/brokers/budget
   account/sam/models/budget
