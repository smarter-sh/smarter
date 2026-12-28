"""
The web console's diagrams of the combined effect of a resource's settings.

Settings say what each part does, and the diagrams show what they do together:

- :mod:`~smarter.apps.backoffice.console.diagrams.prompt_path`: what happens to a prompt, from guardrail to guardrail,
  and what they do to a text that the user tries;
- :mod:`~smarter.apps.backoffice.console.diagrams.budget_checks`: the budgets that a prompt must respect, and which one
  stops it first;
- :mod:`~smarter.apps.backoffice.console.diagrams.change_reach`: everything that uses a resource, directly or not, which
  a change to it reaches.

Each is worked out from the code that runs the prompts, checks the budgets and finds the dependents, so that a diagram
and the platform never disagree. :mod:`~smarter.apps.backoffice.console.diagrams.contract` has their JSON, and
:mod:`~smarter.apps.backoffice.console.diagrams.views` their endpoints.
"""
