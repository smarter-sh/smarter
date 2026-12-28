"""
The signals of Smarter Extensions: their installation, and the calls of their tools.

The installer sends the first five, and the runner of an extension's tools sends the others.

The receivers in :mod:`smarter.apps.backoffice.llmtool.receivers.extension` log them.
"""

from django.dispatch import Signal

extension_installed = Signal()
"""
Sent after an extension is installed for the first time.

:param extension: The Extension.
:param version: The ExtensionVersion that was installed.

.. code-block:: python

    extension_installed.send(sender=self.__class__, extension=extension, version=version)
"""

extension_upgraded = Signal()
"""
Sent after an installed extension's version changes, by an update or a rollback.

:param extension: The Extension.
:param version: The ExtensionVersion that now runs.
:param previous_version: The version string that it replaced.

.. code-block:: python

    extension_upgraded.send(sender=self.__class__, extension=extension, version=version, previous_version="1.0.0")
"""

extension_uninstalled = Signal()
"""
Sent after an extension is uninstalled.

:param slug: The slug of the extension that was uninstalled.

.. code-block:: python

    extension_uninstalled.send(sender=self.__class__, slug="weather")
"""

extension_enabled = Signal()
"""
Sent after an extension is enabled.

:param extension: The Extension.

.. code-block:: python

    extension_enabled.send(sender=self.__class__, extension=extension)
"""

extension_disabled = Signal()
"""
Sent after an extension is disabled.

:param extension: The Extension.
:param reason: Why it was disabled, e.g. a manifest could not be applied, or an administrator disabled it.

.. code-block:: python

    extension_disabled.send(sender=self.__class__, extension=extension, reason="disabled by admin")
"""

extension_tool_called = Signal()
"""
Sent when an LLM calls one of an extension's tools.

:param slug: The extension's slug.
:param version: The extension's version.
:param tool_name: The tool's name.
:param arguments: The arguments the LLM sent.

.. code-block:: python

    extension_tool_called.send(sender=self.__class__, slug="weather", version="1.0.0", tool_name="get_weather", arguments={})
"""

extension_tool_responded = Signal()
"""
Sent when one of an extension's tools returns a result.

:param slug: The extension's slug.
:param version: The extension's version.
:param tool_name: The tool's name.
:param characters: The length of the result, as JSON.
:param cached: True if the result came from the cache, without running the tool. See
        :attr:`~smarter.apps.backoffice.llmtool.extension.protocol.SmarterExtensionTool.cache_ttl`.

.. code-block:: python

    extension_tool_responded.send(sender=self.__class__, slug="weather", version="1.0.0", tool_name="get_weather", characters=1024, cached=False)
"""

extension_tool_failed = Signal()
"""
Sent when one of an extension's tools fails: its arguments are invalid, it raises, or it times out.

:param slug: The extension's slug.
:param version: The extension's version.
:param tool_name: The tool's name.
:param error: What went wrong.

.. code-block:: python

    extension_tool_failed.send(sender=self.__class__, slug="weather", version="1.0.0", tool_name="get_weather", error="timed out")
"""

extension_tool_completed = Signal()
"""
Sent when a call to one of an extension's tools ends, successfully or not.

It is always the last signal of the call.

:param slug: The extension's slug.
:param version: The extension's version.
:param tool_name: The tool's name.
:param success: False if extension_tool_failed was sent.
:param duration: The seconds that the call took.

.. code-block:: python

    extension_tool_completed.send(sender=self.__class__, slug="weather", version="1.0.0", tool_name="get_weather", success=True, duration=0.8)
"""
