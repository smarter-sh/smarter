"""
Provides the constants of the api's demo endpoints, ``/api/v1/demos/``.

The endpoints serve the data of Stackademy, the fictional code academy of the platform's example resources. They read
their password and their database through two connections that belong to the Smarter account, and which the Stackademy
project's manifests declare. The names here must match those manifests.
"""

namespace = "demos"
"""The url namespace of the demo endpoints, within ``api:v1``."""

STACKADEMY_API_CONNECTION_NAME = "stackademy_catalog_api"
"""
The Stackademy ApiConnection, whose ``apiKey`` Secret is the password of the Stackademy course catalogue.

It is in the Stackademy project, https://github.com/smarter-sh/stackademy, which ``manage.py load_from_github``
applies. The course catalogue accepts the ``apiKey`` of the Smarter
account's connection, so the Secret's name is only in the connection's manifest.
"""

STACKADEMY_WEB_CONNECTION_NAME = "stackademy_web_db"
"""
The Stackademy SqlConnection of the enrollment endpoints, which read the promotions and the sales taxes.

It connects as ``stackademy_web``, a read-only user of the ``stackademy`` database that may read only its
``courses``, ``promo_codes`` and ``tax_rates`` tables. Like :data:`STACKADEMY_API_CONNECTION_NAME`, it is in the
Stackademy project, which ``manage.py load_from_github`` applies to the Smarter account.
"""
