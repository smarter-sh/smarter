"""Constants for the api's demo end points, ``/api/v1/demos/``."""

namespace = "demos"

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
