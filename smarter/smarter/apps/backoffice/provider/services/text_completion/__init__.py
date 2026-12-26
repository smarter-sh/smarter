"""
Text completion: how Smarter talks to an LLM provider.

- :mod:`.apis`: the translation of Smarter's requests and answers into each api that a Provider may speak (ADR-045).
- :mod:`.lib`: the types and names that describe a conversation, which the harness shares with the rest of Smarter.
- :mod:`.contracts` and :mod:`.const`: the package's contracts and constants.

The harness, which runs every prompt through these apis, is the app :mod:`smarter.apps.backoffice.harness` (ADR-056).
This package never imports it.
"""
