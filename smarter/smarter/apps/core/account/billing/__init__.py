"""
Billing: recording what LLM calls cost and who pays for them, and reporting it to users.

- :mod:`~smarter.apps.core.account.billing.token_usage` reports the tokens that a user's LLM requests used, for the
  dashboard's chart and the REST api.
- :mod:`~smarter.apps.core.account.billing.model_calls` journals and charges an LLM call that the platform makes outside
  the main conversation of a prompt, such as a Guardrail's LLM judge.
- :mod:`~smarter.apps.core.account.billing.retention` deletes the charges of journaled requests when their journal
  entries are deleted.

Charges themselves are created by the Celery tasks of :mod:`smarter.apps.core.account.tasks.billing`. The models that
store charges and prices are in :mod:`smarter.apps.core.account.models`.
"""
