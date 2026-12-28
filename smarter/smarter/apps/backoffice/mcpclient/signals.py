"""
The Django signals of the mcpclient app.

They report the lifecycle of the connections to MCP servers, and of the tool calls and resource reads that LLMs make
through them. :mod:`smarter.apps.backoffice.mcpclient.receivers` logs each one.

- Connections: :data:`mcpclient_connected` and :data:`mcpclient_connection_failed`, from
  :func:`~smarter.apps.backoffice.mcpclient.caching.connect`.
- Tool calls: :data:`mcpclient_tool_called`, then one of :data:`mcpclient_tool_responded`,
  :data:`mcpclient_resource_read` or :data:`mcpclient_tool_failed`, from
  :meth:`MCPToolkit.call() <smarter.apps.backoffice.mcpclient.toolkit.MCPToolkit.call>`.
- Definitions that await approval: :data:`mcpclient_tool_pin_pending`, from
  :func:`~smarter.apps.backoffice.mcpclient.pins.sync_pins`.
- Requests to the REST api: :data:`mcpclient_called`.
"""

from django.dispatch import Signal

mcpclient_called = Signal()
"""
Sent when a REST api view has found the MCPClient of a request, before the view does its work.

:param mcpclient: The MCPClient.
:param request: The HTTP request.
:param args: The view's positional arguments, always empty.
:param kwargs: The view's url arguments.

.. code-block:: python

    mcpclient_called.send(sender=self.__class__, mcpclient=mcpclient, request=request, args=(), kwargs=kwargs)
"""

mcpclient_connected = Signal()
"""
Sent when Smarter has connected to an MCP server and read its catalog.

A catalog that comes from the cache sends nothing.

:param mcpclient: The MCPClient, with its new connection status.
:param catalog: The :class:`~smarter.apps.backoffice.mcpclient.connection.MCPServerCatalog` that the server reported.

.. code-block:: python

    mcpclient_connected.send(sender=get_cached_catalog, mcpclient=mcpclient, catalog=catalog)
"""

mcpclient_connection_failed = Signal()
"""
Sent when Smarter could not connect to an MCP server, or read its catalog.

:param mcpclient: The MCPClient.
:param error: A description of the error.
:param repeated: Whether the MCPClient's last connection had failed too. Optional; receivers default it to False.

.. code-block:: python

    mcpclient_connection_failed.send(sender=get_cached_catalog, mcpclient=mcpclient, error=e.message, repeated=False)
"""

mcpclient_tool_called = Signal()
"""
Sent when an LLM calls an MCP server's tool, or reads a resource, before the call.

:param mcpclient: The MCPClient.
:param tool_name: The name of the tool, as the server reports it, or ``read_resource``.
:param arguments: The call's arguments, which may contain a person's data: never log them.

.. code-block:: python

    mcpclient_tool_called.send(sender=self.__class__, mcpclient=mcpclient, tool_name=name, arguments=arguments)
"""

mcpclient_tool_responded = Signal()
"""
Sent when an MCP server's tool has returned a result, including an error that the tool itself reports.

:param mcpclient: The MCPClient.
:param tool_name: The name of the tool.
:param is_error: Whether the tool reported an error.
:param characters: The length of the result that the LLM reads.
:param cached: Whether the result came from the cache, without calling the tool. Only read-only tools are cached, and
    errors never are.

.. code-block:: python

    mcpclient_tool_responded.send(
        sender=self.__class__, mcpclient=mcpclient, tool_name=name, is_error=False, characters=1234, cached=False
    )
"""

mcpclient_tool_failed = Signal()
"""
Sent when an MCP server's tool could not be called, e.g. because the server is unreachable.

:param mcpclient: The MCPClient.
:param tool_name: The name of the tool, or ``read_resource``.
:param error: A description of the error, without the id of the chat's signed-in user.

.. code-block:: python

    mcpclient_tool_failed.send(sender=self.__class__, mcpclient=mcpclient, tool_name=name, error=error)
"""

mcpclient_resource_read = Signal()
"""
Sent when an LLM has read an MCP server's resource.

:param mcpclient: The MCPClient.
:param uri: The URI of the resource.
:param characters: The length of the content that the LLM reads.
:param cached: Whether the content came from the cache, without reading the resource.

.. code-block:: python

    mcpclient_resource_read.send(sender=self.__class__, mcpclient=mcpclient, uri=uri, characters=1234, cached=False)
"""

mcpclient_tool_pin_pending = Signal()
"""
Sent when an MCP server's tool, or its instructions, has a new definition that awaits approval.

The LLM is not offered the tool, or the instructions, until the MCPClient's owner approves the definition. See
:mod:`smarter.apps.backoffice.mcpclient.pins`.

:param mcpclient: The MCPClient.
:param pin: The pending :class:`~smarter.apps.backoffice.mcpclient.models.MCPToolPin`.

.. code-block:: python

    mcpclient_tool_pin_pending.send(sender=sync_pins, mcpclient=mcpclient, pin=pin)
"""
