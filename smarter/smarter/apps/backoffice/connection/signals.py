"""
The signals that report the attempts, successes and failures of connections and their queries.

:class:`~smarter.apps.backoffice.connection.models.SqlConnection` and
:class:`~smarter.apps.backoffice.connection.models.ApiConnection` send them each time they reach, or fail to reach, a
database or an API. The receivers in :mod:`smarter.apps.backoffice.connection.receivers` write them to the log.

A connection and a query are reported separately, because they fail for different reasons. If the credentials are
rejected, the owner of the connection must act. If the connection works but the query fails, the plugin's SQL or
endpoint is at fault.

To respond to a signal, connect a receiver to it:

.. code-block:: python

    from django.dispatch import receiver

    from smarter.apps.backoffice.connection.signals import sql_connection_failed

    @receiver(sql_connection_failed, dispatch_uid="count_failed_sql_connections")
    def count_failed_sql_connections(sender, connection, error, **kwargs):
        ...

A receiver runs in the process and the request that sent the signal, and must not log the connection's credentials.
"""

from django.dispatch import Signal

sql_connection_attempted = Signal()
"""
Signal sent when a SQL connection is attempted.

**Arguments**

- ``connection``: The SQL connection instance being attempted.

Example::

    sql_connection_attempted.send(sender=self.__class__, connection=self)
"""

sql_connection_success = Signal()
"""
Signal sent when a SQL connection is successful.

**Arguments**

- ``connection``: The SQL connection instance that was successful.

Example::

    sql_connection_success.send(sender=self.__class__, connection=self)
"""

sql_connection_failed = Signal()
"""
Signal sent when a SQL connection fails.

**Arguments**

- ``connection``: The SQL connection instance that failed.
- ``error``: The error message associated with the failure.

Example::

    sql_connection_failed.send(sender=self.__class__, connection=self, error=msg)
"""
sql_connection_query_attempted = Signal()
"""
Signal sent when a SQL connection query is attempted.

**Arguments**

- ``connection``: The SQL connection instance being queried.
- ``sql``: The SQL query being executed.
- ``limit``: The limit applied to the query (if any).

Example::

    sql_connection_query_attempted.send(sender=self.__class__, connection=self, sql=sql, limit=limit)
"""

sql_connection_query_success = Signal()
"""
Signal sent when a SQL connection query is successful.

**Arguments**

- ``connection``: The SQL connection instance that was queried.
- ``sql``: The SQL query that was executed.
- ``limit``: The limit applied to the query (if any).

Example::

    sql_connection_query_success.send(sender=self.__class__, connection=self, sql=sql, limit=limit)
"""

sql_connection_query_failed = Signal()
"""
Signal sent when a SQL connection query fails.

**Arguments**

- ``connection``: The SQL connection instance that was queried.
- ``sql``: The SQL query that was executed.
- ``limit``: The limit applied to the query (if any).
- ``error``: The error message associated with the failure.

Example::

    sql_connection_query_failed.send(
        sender=self.__class__, connection=self, sql=sql, limit=limit, error=str(e)
    )
"""

sql_connection_validated = Signal()
"""
Signal sent when a SQL connection is validated.

**Arguments**

- ``connection``: The SQL connection instance that was validated.

Example::

    sql_connection_validated.send(sender=self.__class__, connection=self)
"""

api_connection_attempted = Signal()
"""
Signal sent when an API connection is attempted.

**Arguments**

- ``connection``: The API connection instance being attempted.

Example::

    api_connection_attempted.send(sender=self.__class__, connection=self)
"""

api_connection_success = Signal()
"""
Signal sent when an API connection is successful.

**Arguments**

- ``connection``: The API connection instance that was successful.
- ``status_code``: The response's HTTP status.
- ``error``: Why the query failed, when the connection worked but the query didn't.

Example::

    api_connection_success.send(sender=self.__class__, connection=self, status_code=200)
"""

api_connection_failed = Signal()
"""
Signal sent when an API connection fails.

**Arguments**

- ``connection``: The API connection instance that failed.
- ``status_code``: The response's HTTP status, or None when there was no response.
- ``error``: Why it failed.

Example::

    api_connection_failed.send(sender=self.__class__, connection=self, status_code=None, error=error)
"""

api_connection_query_attempted = Signal()
"""
Signal sent when an API connection query is attempted.

**Arguments**

- ``connection``: The API connection instance being queried.

Example::

    api_connection_query_attempted.send(sender=self.__class__, connection=self)
"""

api_connection_query_success = Signal()
"""
Signal sent when an API connection query is successful.

**Arguments**

- ``connection``: The API connection instance that was queried.
- ``status_code``: The response's HTTP status. The response itself isn't sent: it stays where the call ran, which may be
  a worker (ADR-038), and it can hold personal data.

Example::

    api_connection_query_success.send(sender=self.__class__, connection=self, status_code=200)
"""

api_connection_query_failed = Signal()
"""
Signal sent when an API connection query fails.

**Arguments**

- ``connection``: The API connection instance that was queried.
- ``status_code``: The response's HTTP status, or None when there was no response.
- ``error``: Why the query failed.

Example::

    api_connection_query_failed.send(sender=self.__class__, connection=self, status_code=404, error=error)
"""
