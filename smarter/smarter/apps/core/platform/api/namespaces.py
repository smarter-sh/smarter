"""
The names under which Django finds the URLs of the API.

Code that needs the URL of an endpoint asks Django for it by name, e.g. ``api:web:guardrail:...``, so that the path can
change without breaking the code. The first parts of such a name are the same for every app, and are defined here once.
An app's ``api/web/urls.py`` adds its own namespace to :data:`path_namespace`. The namespaces are those that the
project's root URL configuration mounts.
"""

api_namespace = "api"
"""The URL namespace of the API, mounted at ``/api/``."""

web_namespace = "web"
"""The URL namespace of the web console's API, mounted at ``/api/web/``."""

path_namespace = f"{api_namespace}:{web_namespace}"
"""
The namespaces of the web console's API, from the root URL configuration: ``api:web``.

An app's ``api/web/urls.py`` prefixes its own namespace with it, e.g.
``f"{path_namespace}:{namespace}"`` is ``api:web:guardrail``.
"""
