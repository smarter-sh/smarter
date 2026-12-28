"""
The signals of ApiPlugin tool calls.

One tool call sends ``started``, then ``authenticated`` or ``authentication_failed`` if its request reaches the API,
then ``responded`` or ``failed``, and always ``completed``.

The receivers in :mod:`smarter.apps.backoffice.llmtool.receivers.api` log them.
"""

from django.dispatch import Signal

api_plugin_request_started = Signal()
"""
Sent when an ApiPlugin tool call begins: a remote API request.

:param plugin: The ApiPlugin instance.
:param function_args: The tool call's arguments, as the LLM sent them.

.. code-block:: python

    api_plugin_request_started.send(sender=self.__class__, plugin=self, function_args=function_args)
"""

api_plugin_authenticated = Signal()
"""
Sent when the plugin's remote API accepts the request's credentials, that is, responds with any status other than HTTP 401 or 403.

Not sent when the response is served from the cache.

:param plugin: The ApiPlugin instance.
:param connection: The name of the ApiConnection.
:param auth_method: The ApiConnection's authentication method, e.g. ``none``, ``basic`` or ``token``.
:param status_code: The HTTP status code of the response.

.. code-block:: python

    api_plugin_authenticated.send(sender=self.__class__, plugin=self, connection="stackademy", auth_method="token", status_code=200)
"""

api_plugin_authentication_failed = Signal()
"""
Sent when the plugin's remote API rejects the request's credentials, with HTTP 401 or 403.

:param plugin: The ApiPlugin instance.
:param connection: The name of the ApiConnection.
:param auth_method: The ApiConnection's authentication method.
:param status_code: The HTTP status code of the response.
:param error: What went wrong.

.. code-block:: python

    api_plugin_authentication_failed.send(sender=self.__class__, plugin=self, connection="stackademy", auth_method="token", status_code=401, error="HTTP 401")
"""

api_plugin_responded = Signal()
"""
Sent when an ApiPlugin tool call returns its response to the LLM.

:param plugin: The ApiPlugin instance.
:param response: The JSON response, as a dict or list, or an empty string if it was empty.
:param cached: True if the response was served from the cache.
:param method: The HTTP method.
:param endpoint: The endpoint, with its placeholders interpolated.

.. code-block:: python

    api_plugin_responded.send(sender=self.__class__, plugin=self, response=[{"id": 1}], cached=False, method="GET", endpoint="/v1/courses/")
"""

api_plugin_failed = Signal()
"""
Sent when an ApiPlugin tool call fails, whether it raises or returns an empty response to the LLM.

:param plugin: The ApiPlugin instance.
:param error: What went wrong. It never contains credentials.

.. code-block:: python

    api_plugin_failed.send(sender=self.__class__, plugin=self, error="API request failed: GET /v1/courses/")
"""

api_plugin_request_completed = Signal()
"""
Sent when an ApiPlugin tool call ends, successfully or not.

It is always the last signal of the call.

:param plugin: The ApiPlugin instance.
:param success: False if api_plugin_failed was sent.
:param duration: The seconds that the tool call took.

.. code-block:: python

    api_plugin_request_completed.send(sender=self.__class__, plugin=self, success=True, duration=0.42)
"""
