"""
The Provider app's endpoints in the web console's api, mounted at ``/api/web/provider/`` (ADR-034).

The web console calls them with the user's session cookie, never a third-party client. :mod:`.urls` routes them;
``reports/`` holds the Provider's usage report and its models' costs, whose JSON Schema
(``reports/provider-usage.schema.json``) the console generates its TypeScript types from. The REST api that
clients use is :mod:`smarter.apps.backoffice.provider.api.v1`.
"""
