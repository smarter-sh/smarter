"""
The apis that Smarter speaks to LLM providers, one module per api (ADR-045).

- :mod:`.base`: the abstract :class:`~.base.ProviderApi`, and
  :func:`~.base.provider_api_for`, which builds the api that a Provider speaks.
- :mod:`.openai`: OpenAI's v1/chat/completions, which most LLM providers offer. Smarter's conversations are already in
  its format.
- :mod:`.anthropic`: Anthropic's v1/messages, into which Smarter's requests are translated, and its answers back.
- :mod:`.context_overflow`: what a provider's error says about a request that is too long.
"""
