"""
Django signals of the MCPServer app.

The MCPServer sends them when a client calls one, and when one of their tools is called. The
indexers send them after each attempt to index a repository or the blog. Their receivers, in
:mod:`smarter.apps.backoffice.mcpserver.receivers`, log each event, and make the cached tool results
stale when an index changes. Other apps may connect their own receivers.
"""

from django.dispatch import Signal

mcpserver_called = Signal()
"""
Sent when a client sends a JSON-RPC request, or a notification, to the MCPServer.

:mod:`smarter.apps.backoffice.mcpserver.protocol.base` sends it before the request is handled.
:func:`~smarter.apps.backoffice.mcpserver.receivers.handle_mcpserver_called` logs it.

:param server: The server's name, e.g. ``smarter-project-smarter-cli``.
:param method: The JSON-RPC method, e.g. ``tools/call``.

.. code-block:: python

    mcpserver_called.send(sender=self.__class__, server=self.name, method="tools/list")
"""

mcpserver_tool_called = Signal()
"""
Sent when one of the MCPServer's tools has been called.

:mod:`smarter.apps.backoffice.mcpserver.protocol.base` sends it after the tool has returned a result, or raised
:class:`~smarter.apps.backoffice.mcpserver.exceptions.SmarterMCPServerToolError`.
:func:`~smarter.apps.backoffice.mcpserver.receivers.handle_mcpserver_tool_called` logs it.

:param server: The server's name.
:param tool_name: The tool's name.
:param arguments: The tool's arguments.
:param is_error: Whether the tool returned an error.
:param characters: The length of the result.

.. code-block:: python

    mcpserver_tool_called.send(
        sender=self.__class__,
        server=self.name,
        tool_name="read_file",
        arguments={},
        is_error=False,
        characters=1200,
    )
"""

mcpserver_repository_indexed = Signal()
"""
Sent when a repository, or the blog, has been indexed at a new commit.

:func:`smarter.apps.backoffice.mcpserver.services.indexing.github.index_repository` and
:func:`smarter.apps.backoffice.mcpserver.services.indexing.blog.index_blog` send it, unless the index was already up to
date. :func:`~smarter.apps.backoffice.mcpserver.receivers.handle_mcpserver_repository_indexed` makes the cached tool
results stale, and logs it.

:param index: The repository's :class:`~smarter.apps.backoffice.mcpserver.models.RepositoryIndex`.

.. code-block:: python

    mcpserver_repository_indexed.send(sender=index_repository, index=index)
"""

mcpserver_repository_index_failed = Signal()
"""
Sent when a repository, or the blog, could not be indexed.

:func:`smarter.apps.backoffice.mcpserver.services.indexing.github.index_repository` and
:func:`smarter.apps.backoffice.mcpserver.services.indexing.blog.index_blog` send it after the error is recorded in the
index's ``error``. :func:`~smarter.apps.backoffice.mcpserver.receivers.handle_mcpserver_repository_index_failed` logs it
at WARNING.

:param repository: The repository's name.
:param error: Why it could not be indexed.

.. code-block:: python

    mcpserver_repository_index_failed.send(sender=index_repository, repository="smarter-cli", error="...")
"""
