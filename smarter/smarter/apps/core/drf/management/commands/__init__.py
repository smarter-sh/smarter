"""
The ``manage.py`` commands of the API Keys app, for creating a key without the web console.

- :mod:`~smarter.apps.core.drf.management.commands.create_api_key` creates a key for any user, and prints its token. An
  operator runs it on the server, for example for an installation script.
- :mod:`~smarter.apps.core.drf.management.commands.export_api_keys_schema` writes the JSON Schema of the API key
  manager, from which the web console generates its TypeScript types. A developer runs it after changing the contract.
"""
