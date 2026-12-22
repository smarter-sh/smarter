Diagrams of a Resource
======================

Some settings are easier to see than to read about. The web console draws three pictures of what a resource's
settings result in. The server works each one out from the rules that the platform itself follows, so that a picture
never disagrees with what happens, and ``@smarter/common``'s ``Diagrams`` components only draw it:

- **What happens to a prompt**, of an :doc:`LLMClient </smarter-resources/smarter-llmclient>` or a
  :doc:`Proxy </smarter-resources/smarter-proxy>`, is the list of guardrails that
  :class:`~smarter.apps.backoffice.guardrail.services.pipeline.GuardrailPipeline` runs, in its order, with the model between
  them. A user can try a text on them. That is a dry run: no event is recorded, the text is never logged, and the
  LLMClient's model doesn't see it. A guardrail that calls a model of its own still does, and the user is charged for
  it, so a budget that is used up refuses the try with a 402.
- **Which budget stops a prompt first**, of an LLMClient or a Proxy, is the budgets of the same resources that a
  prompt is charged to. The pace of what was spent so far says which limit is reached first. It says nothing until a
  twentieth of a billing period has passed, or, for a limit on the total, a day. An LLMClient's prompts are paid by the
  user in the workbench, and by its owner once it is deployed: ``?payer=owner`` answers for the second.
- **What a change reaches**, of any resource, follows
  :meth:`~smarter.lib.manifest.broker.AbstractBroker.dependents` from one resource to the next until nothing uses them.
  It draws up to six resources at each step, the ones that people use now first, and counts the others.

The first two are the Guardrails and Budgets tabs of the Prompt Engineer's Workbench, and of a Proxy's detail. The
third is at the top of every resource's Dependencies tab.

The endpoints are ``prompt-path/``, ``budgets/`` and ``change-reach/``, under
``/api/web/dashboard/diagrams/<record locator>/``. A resource that the user may not read is a 404. One that takes part
in a picture, but that the user may not read, is in it without its name, and an account is named only to those who may
open it. A budget that the user may not see is a resource that says so, and nothing more.

The JSON has no sentences: the console writes them, in the user's language. Its Pydantic models are in
:mod:`smarter.apps.backoffice.dashboard.diagrams.contract`, and ``make resource-diagrams-contract`` writes their JSON Schema,
``resource-diagrams.schema.json``, from which the console generates its TypeScript types.

.. automodule:: smarter.apps.backoffice.dashboard.diagrams.contract
    :members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.dashboard.diagrams.prompt_path
    :members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.dashboard.diagrams.budget_checks
    :members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.dashboard.diagrams.change_reach
    :members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.dashboard.diagrams.accounts
    :members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.dashboard.diagrams.views
    :members:
    :show-inheritance:
