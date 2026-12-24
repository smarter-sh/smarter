"""
Text completion: how Smarter answers a prompt with an LLM.

:mod:`.providers` builds the harness for a prompt (``OpenAICompatibleClientFactory``), and :mod:`.lib.harness` runs
it: the one :class:`~.lib.harness.SmarterHarness` that every prompt goes through, whatever its Provider (ADR-045).
:mod:`.lib` also holds what the harness shares with the rest of Smarter: the message thread's types, the prompt
cache, the budgets and the exception map. The other modules hold this package's constants, contracts and validators.
"""
