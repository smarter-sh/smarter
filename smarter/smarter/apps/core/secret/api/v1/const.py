"""
The constant of the first version of the Secrets' REST API: the version's name.

``namespace`` is ``v1``, the version in the path ``/api/v1/secrets/``. The URL patterns in
:mod:`smarter.apps.core.secret.api.v1.urls` are named after the app instead, with ``namespace`` from
:mod:`smarter.apps.core.secret.const`.
"""

namespace = "v1"
