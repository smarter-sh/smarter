"""
The web console's diagrams of what a resource's settings result in.

Settings say what each part does, and the diagrams show what they do together:

- :mod:`~smarter.apps.backoffice.dashboard.diagrams.prompt_path`: what happens to a prompt, from guardrail to guardrail, and what
  they do to a text that the user tries;
- :mod:`~smarter.apps.backoffice.dashboard.diagrams.budget_checks`: the budgets that a prompt must respect, and which one stops it
  first;
- :mod:`~smarter.apps.backoffice.dashboard.diagrams.change_reach`: everything that uses a resource, directly or not, which a change
  to it reaches.

Each is worked out from the code that runs the prompts, checks the budgets and finds the dependents, so that a diagram
and the platform never disagree. :mod:`~smarter.apps.backoffice.dashboard.diagrams.contract` has their JSON, and
:mod:`~smarter.apps.backoffice.dashboard.diagrams.views` their endpoints.
"""
