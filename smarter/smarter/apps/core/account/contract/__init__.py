"""
The Account app's part of the API contract: what the REST API promises to return about accounts and their users.

Almost every response of the REST API says to whom something belongs. An LLMClient, a Secret and a Guardrail are each
returned with their owner, and the owner has the same structure in all of them. Client libraries in other languages
depend on that structure, so it is defined once, as Pydantic models, and published in the API's OpenAPI document.

:mod:`smarter.apps.core.account.contract.models` contains the models:

- **The owner of a resource**, which the contracts of the other apps include, such as those of LLMClients and
  Guardrails: :class:`~smarter.apps.core.account.contract.models.AccountApiUserProfile`.
- **The accounts, users, profiles and contacts** that ``/api/v1/accounts/`` returns.

Changing a model changes the published API. :doc:`The API Contract
</smarter-framework/smarter-api/api-contract>` describes how the contract is published, and how to change it.
"""
