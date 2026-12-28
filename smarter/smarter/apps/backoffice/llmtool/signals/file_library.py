"""
The signals of FileLibraryPlugin tool calls.

One tool call sends ``started``, then ``authenticated`` or ``authentication_failed`` if it lists the storage, then
``responded`` or ``failed``, and always ``completed``.

The receivers in :mod:`smarter.apps.backoffice.llmtool.receivers.file_library` log them.
"""

from django.dispatch import Signal

file_library_plugin_request_started = Signal()
"""
Sent when a FileLibraryPlugin tool call begins: a request for files.

:param plugin: The FileLibraryPlugin instance.
:param function_args: The tool call's arguments, as the LLM sent them.

.. code-block:: python

    file_library_plugin_request_started.send(sender=self.__class__, plugin=self, function_args=function_args)
"""

file_library_plugin_authenticated = Signal()
"""
Sent when the operator's storage lets Smarter list its files, through the plugin's IAM role.

Not sent when the listing is served from the cache.

:param plugin: The FileLibraryPlugin instance.
:param provider: The storage, ``s3``.

.. code-block:: python

    file_library_plugin_authenticated.send(sender=self.__class__, plugin=self, provider="s3")
"""

file_library_plugin_authentication_failed = Signal()
"""
Sent when Smarter can't list the operator's files: the IAM role refused to be assumed, e.g. for a trust policy without the plugin's external id, or the role may not list the bucket.

:param plugin: The FileLibraryPlugin instance.
:param provider: The storage, ``s3``.
:param error: What went wrong. It never contains credentials.

.. code-block:: python

    file_library_plugin_authentication_failed.send(sender=self.__class__, plugin=self, provider="s3", error="the role could not be assumed")
"""

file_library_plugin_responded = Signal()
"""
Sent when a FileLibraryPlugin tool call returns its response to the LLM.

:param plugin: The FileLibraryPlugin instance.
:param response: The files returned to the LLM, each with its name, type and link.
:param cached: True if the listing of the files was served from the cache. The filters and selection run either way.
:param query: The words that the LLM matched against the files' names, or an empty string.

.. code-block:: python

    file_library_plugin_responded.send(sender=self.__class__, plugin=self, response=[{"name": "week-1.pdf", ...}], cached=False, query="week 1")
"""

file_library_plugin_failed = Signal()
"""
Sent when a FileLibraryPlugin tool call fails, whether it raises or returns an empty response to the LLM.

:param plugin: The FileLibraryPlugin instance.
:param error: What went wrong. It never contains credentials.

.. code-block:: python

    file_library_plugin_failed.send(sender=self.__class__, plugin=self, error="the bucket could not be listed.")
"""

file_library_plugin_request_completed = Signal()
"""
Sent when a FileLibraryPlugin tool call ends, successfully or not.

It is always the last signal of the call.

:param plugin: The FileLibraryPlugin instance.
:param success: False if file_library_plugin_failed was sent.
:param duration: The seconds that the tool call took.

.. code-block:: python

    file_library_plugin_request_completed.send(sender=self.__class__, plugin=self, success=True, duration=0.42)
"""
