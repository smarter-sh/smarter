"""Signals of FileLibraryPlugin tool calls."""

from django.dispatch import Signal

file_library_plugin_request_started = Signal()
"""
Signal sent when a FileLibraryPlugin tool call begins: a request for files.

Arguments:
    plugin: The FileLibraryPlugin instance.
    function_args: The tool call's arguments, as the LLM sent them.

Example::

    file_library_plugin_request_started.send(sender=self.__class__, plugin=self, function_args=function_args)
"""

file_library_plugin_authenticated = Signal()
"""
Signal sent when the operator's storage lets Smarter list its files, through the plugin's IAM role.

Not sent when the listing is served from the cache.

Arguments:
    plugin: The FileLibraryPlugin instance.
    provider: The storage, ``s3``.

Example::

    file_library_plugin_authenticated.send(sender=self.__class__, plugin=self, provider="s3")
"""

file_library_plugin_authentication_failed = Signal()
"""
Signal sent when Smarter can't list the operator's files: the IAM role refused to be assumed, e.g. for a trust policy without the plugin's external id, or the role may not list the bucket.

Arguments:
    plugin: The FileLibraryPlugin instance.
    provider: The storage, ``s3``.
    error: What went wrong. It never contains credentials.

Example::

    file_library_plugin_authentication_failed.send(sender=self.__class__, plugin=self, provider="s3", error="the role could not be assumed")
"""

file_library_plugin_responded = Signal()
"""
Signal sent when a FileLibraryPlugin tool call returns its response to the LLM.

Arguments:
    plugin: The FileLibraryPlugin instance.
    response: The files returned to the LLM, each with its name, type and link.
    cached: True if the listing of the files was served from the cache. The filters and selection run either way.
    query: The words that the LLM matched against the files' names, or an empty string.

Example::

    file_library_plugin_responded.send(sender=self.__class__, plugin=self, response=[{"name": "week-1.pdf", ...}], cached=False, query="week 1")
"""

file_library_plugin_failed = Signal()
"""
Signal sent when a FileLibraryPlugin tool call fails, whether it raises or returns an empty response to the LLM.

Arguments:
    plugin: The FileLibraryPlugin instance.
    error: What went wrong. It never contains credentials.

Example::

    file_library_plugin_failed.send(sender=self.__class__, plugin=self, error="the bucket could not be listed.")
"""

file_library_plugin_request_completed = Signal()
"""
Signal sent when a FileLibraryPlugin tool call ends, successfully or not.

It is always the last signal of the call.

Arguments:
    plugin: The FileLibraryPlugin instance.
    success: False if file_library_plugin_failed was sent.
    duration: The seconds that the tool call took.

Example::

    file_library_plugin_request_completed.send(sender=self.__class__, plugin=self, success=True, duration=0.42)
"""
