"""
The url namespace of the Provider app's REST api, version 1.

``smarter.apps.backoffice.api.v1.urls`` mounts :mod:`smarter.apps.backoffice.provider.api.v1.urls` at
``/api/v1/providers/``. That urlconf's ``app_name`` is :data:`namespace`, so its url names are reversed within it.
"""

namespace = "v1"
"""The namespace of the routes in :mod:`smarter.apps.backoffice.provider.api.v1.urls`."""
