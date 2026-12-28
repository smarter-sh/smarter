"""
The Django models of connections: how Smarter reaches an API or a database that belongs to someone else.

- :class:`SqlConnection` stores the address, login and TLS settings of a SQL database, and runs queries on it.
- :class:`ApiConnection` stores the address and authentication of a web API, and sends requests to it.
- :class:`ConnectionBase` holds what the two have in common, and has a row for each connection of either kind.

A connection is a resource of its own, separate from the plugins that use it. One person who knows the credentials can
create it once and share it, and any number of SqlPlugins and ApiPlugins can then name it, without their authors ever
seeing the password. The password and the api key are stored as references to Smarter Secrets.

.. code-block:: python

    connection = SqlConnection.objects.with_read_permission_for(user).get(name="stackademy_sql")
    connection.execute_query("SELECT name FROM courses", limit=10)  # '[{"name": "..."}, ...]'
"""

from .api_connection import ApiConnection
from .connection_base import ConnectionBase
from .sql_connection import SqlConnection
from .utils import get_cached_connection_detail_view_and_kind

__all__ = [
    "ConnectionBase",
    "SqlConnection",
    "ApiConnection",
    "get_cached_connection_detail_view_and_kind",
]
