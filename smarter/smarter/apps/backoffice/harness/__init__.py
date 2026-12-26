"""
The Harness app: the code that runs every prompt, for every LLM provider.

A harness is the code around the LLM. It prepares each request, offers the LLM its tools, runs the tool calls that it
asks for, applies guardrails and budgets, compacts long conversations, and records and charges the result (ADR-045,
ADR-056).

- :mod:`~smarter.apps.backoffice.harness.harness`: :class:`~smarter.apps.backoffice.harness.harness.SmarterHarness`,
  which runs one prompt.
- :mod:`~smarter.apps.backoffice.harness.lifecycle`: the steps of a prompt, in order.
- :mod:`~smarter.apps.backoffice.harness.base`: the rules that the steps apply, one module per rule.
- :mod:`~smarter.apps.backoffice.harness.providers`: builds the harness of a prompt, for its Provider.
- :mod:`~smarter.apps.backoffice.harness.prompt_cache`: the cache of the answers to a conversation's first message.
- :mod:`~smarter.apps.backoffice.harness.protocols`: the signatures that a prompt's handler functions must have.
- :mod:`~smarter.apps.backoffice.harness.validators` and :mod:`~smarter.apps.backoffice.harness.utils`: the checks of a
  request, and the parts of its response.

The app has no models and no SAM kind. It imports the Provider app, which holds the Providers and the translation into
each one's api, and no front-office app. Import from the modules above: this package exports nothing of its own, because
Django imports it before the models that the harness uses are ready.
"""
