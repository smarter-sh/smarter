API Key Manager
=================

The web console's API key manager: a Proxy's **API Keys** tab, and an API key's **Usage &
Budgets** tab. It issues keys, optionally scoped to one resource and with an expiry, revokes,
activates and deletes them, attaches budgets to them, and reports each key's usage over the last
30 days. Its routes are under ``/api/web/authtoken/keys/``. Their requests and responses are the
Pydantic models of :mod:`smarter.apps.core.drf.api.web.contract`, whose JSON Schema,
``api-keys.schema.json``, ``make api-keys-contract`` exports for the web console.

Views
-----

.. automodule:: smarter.apps.core.drf.api.web.keys
    :members:
    :undoc-members:
    :show-inheritance:

Contract
--------

.. automodule:: smarter.apps.core.drf.api.web.contract
    :members:
    :undoc-members:
    :show-inheritance:

URLs
----

.. automodule:: smarter.apps.core.drf.api.web.urls
    :members:
    :undoc-members:
    :show-inheritance:
