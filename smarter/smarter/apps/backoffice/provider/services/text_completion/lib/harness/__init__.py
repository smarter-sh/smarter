"""
The harnesses that run prompts against LLM providers.

A harness takes one prompt of a chat session from the person's message to the LLM's answer: it builds the request,
offers the LLM its tools and answers its tool calls, applies guardrails and budgets, charges each resource, and saves
the thread.

- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base`: the base class of every
  harness, which holds the prompt that it runs and its settings, and charges for its tokens.
- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.openai`: the harness of the providers
  whose API is OpenAI-compatible, which is every provider today.
"""
