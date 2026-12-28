"""
The signals of SqlPlugin tool calls.

One tool call sends ``started``, then ``authenticated`` or ``authentication_failed`` if its query runs, then
``responded`` or ``failed``, and always ``completed``.

The receivers in :mod:`smarter.apps.backoffice.llmtool.receivers.sql` log them.
"""

from django.dispatch import Signal

sql_plugin_request_started = Signal()
"""
Sent when a SqlPlugin tool call begins: a SQL query.

:param plugin: The SqlPlugin instance.
:param function_args: The tool call's arguments, as the LLM sent them.

.. code-block:: python

    sql_plugin_request_started.send(sender=self.__class__, plugin=self, function_args=function_args)
"""

sql_plugin_authenticated = Signal()
"""
Sent when the plugin's SqlConnection connects to its database, which includes authenticating to it.

Not sent when the result is served from the cache.

:param plugin: The SqlPlugin instance.
:param connection: The name of the SqlConnection.

.. code-block:: python

    sql_plugin_authenticated.send(sender=self.__class__, plugin=self, connection="stackademy")
"""

sql_plugin_authentication_failed = Signal()
"""
Sent when the plugin's SqlConnection cannot connect to its database: its credentials are rejected, or the database, or its SSH tunnel, cannot be reached.

The database drivers do not tell these apart.

:param plugin: The SqlPlugin instance.
:param connection: The name of the SqlConnection.
:param error: What went wrong.

.. code-block:: python

    sql_plugin_authentication_failed.send(sender=self.__class__, plugin=self, connection="stackademy", error="could not connect to the database")
"""

sql_plugin_responded = Signal()
"""
Sent when a SqlPlugin tool call returns its response to the LLM.

:param plugin: The SqlPlugin instance.
:param response: The query result, as a JSON string, or an empty string if the query returned no rows.
:param cached: True if the result was served from the cache.
:param sql: The SQL query, with the arguments interpolated.

.. code-block:: python

    sql_plugin_responded.send(sender=self.__class__, plugin=self, response='[{"course_code": "CS101"}]', cached=False, sql="SELECT ...;")
"""

sql_plugin_failed = Signal()
"""
Sent when a SqlPlugin tool call fails, whether it raises or returns an empty response to the LLM.

:param plugin: The SqlPlugin instance.
:param error: What went wrong. It never contains credentials.

.. code-block:: python

    sql_plugin_failed.send(sender=self.__class__, plugin=self, error="SQL query failed")
"""

sql_plugin_request_completed = Signal()
"""
Sent when a SqlPlugin tool call ends, successfully or not.

It is always the last signal of the call.

:param plugin: The SqlPlugin instance.
:param success: False if sql_plugin_failed was sent.
:param duration: The seconds that the tool call took.

.. code-block:: python

    sql_plugin_request_completed.send(sender=self.__class__, plugin=self, success=True, duration=0.42)
"""
