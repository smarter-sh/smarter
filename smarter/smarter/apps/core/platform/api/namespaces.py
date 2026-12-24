"""The url namespaces of the api, from the root urlconf."""

api_namespace = "api"
"""The url namespace of the api, mounted at ``/api/``."""

web_namespace = "web"
"""The url namespace of the web console's api, mounted at ``/api/web/``."""

path_namespace = f"{api_namespace}:{web_namespace}"
"""
The web console api's namespaces from the root urlconf, ``api:web``.

An app's ``api/web/urls.py`` prefixes its own namespace with it, e.g.
``f"{path_namespace}:{namespace}"`` is ``api:web:guardrail``.
"""
