"""
The signals that announce the start, the end and the failure of an API request.

Someone who operates the platform wants to see in the log what the API is being asked, and to have the full stack trace
when it fails. The views only announce what happens, and a receiver does the work, so any app can react to a request
without a change to a view. :mod:`smarter.apps.core.platform.receivers` writes the log.

**What it provides**

- :data:`api_request_initiated` and :data:`api_request_completed` are sent by the base views in
  :mod:`smarter.apps.core.account.api.token_authentication_helpers`, and by the views of the CLI's commands.
- :data:`api_request_failed` is sent by the views of the CLI's commands only.

A view that extends none of these base classes sends no signals. A view that extends one of them may send only some:
each class's docstring says which.

The signals of API keys are in :mod:`smarter.apps.core.platform.api.signals`, and the lasting record of each request is
the journal, :mod:`smarter.apps.core.journal`.
"""

from django.dispatch import Signal

api_request_initiated = Signal()
"""
Sent when a view starts to handle an API request.

Arguments:
    instance (View): The view that handles the request.
    request (HttpRequest): The request.

Example::

    api_request_initiated.send(sender=self.__class__, instance=self, request=request)
"""

api_request_completed = Signal()
"""
Sent when a view has the response to an API request.

Arguments:
    instance (View): The view that handled the request.
    request (HttpRequest): The request.
    response (HttpResponse): The response.

Example::

    api_request_completed.send(sender=self.__class__, instance=self, request=request, response=response)
"""
api_request_failed = Signal()
"""
Sent when an API request fails, from inside the view's ``except`` block, before the error response is returned.

Arguments:
    instance (View): The view that handled the request.
    request (HttpRequest): The request.
    response (Optional[HttpResponse]): The response, or None if the view returned none before it failed.
    exception (Exception): The exception that failed the request.
    status (int): The HTTP status of the error response, e.g. 403 or 500.
    description (Optional[str]): The description returned to the client, or None for the exception's own message.

Example::

    api_request_failed.send(
        sender=self.__class__,
        instance=self,
        request=request,
        response=response,
        exception=e,
        status=status,
        description=description,
    )
"""
