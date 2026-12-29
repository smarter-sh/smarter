"""
The guardrails of a Proxy: Guardrails, and content moderation, on the requests that it relays and their answers.

- :mod:`~smarter.apps.backoffice.proxy.guardrails.formats`: where each provider API keeps the text that guardrails
  screen.
- :mod:`~smarter.apps.backoffice.proxy.guardrails.screen`:
  :class:`~smarter.apps.backoffice.proxy.guardrails.screen.ProxyGuardrailScreen`, which the forwarder runs on each
  request and its answer.

A Proxy's guardrails are those its manifest lists in ``spec.guardrails``
(:class:`~smarter.apps.backoffice.proxy.models.ProxyGuardrails`).
"""
