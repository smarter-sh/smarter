"""
The Pydantic models of the manifests of ApiConnections and SqlConnections.

Each kind has its own ``spec``, and shares its ``metadata`` and ``status`` with the other:

- :mod:`~smarter.apps.backoffice.connection.manifest.models.api_connection`
- :mod:`~smarter.apps.backoffice.connection.manifest.models.sql_connection`
- :mod:`~smarter.apps.backoffice.connection.manifest.models.common.connection`, the shared sections
"""
