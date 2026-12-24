"""
Billing: what LLM calls cost and who pays.

- :mod:`~smarter.apps.core.account.billing.prices`: the price catalog, the LLM prices that a new platform starts with.
- :mod:`~smarter.apps.core.account.billing.token_usage`: the tokens that users' LLM requests used.
- :mod:`~smarter.apps.core.account.billing.model_calls`: journaling and charging an LLM call that a resource makes
  for itself, outside a prompt.
"""
