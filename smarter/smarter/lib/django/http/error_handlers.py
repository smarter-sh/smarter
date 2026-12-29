"""
The error views of all URLconfs, which close their database connections.

Under ASGI, Django calls the error view for an exception such as ``Http404``, ``PermissionDenied`` or
``SuspiciousOperation`` with ``sync_to_async(response_for_exception, thread_sensitive=False)``. The view therefore runs
in a thread of the event loop's default executor, outside the request cycle. If ``DEBUG`` is False, the view renders a
template whose context processors query the database, which opens a connection that Django never closes.

Prompts run in the same executor (:func:`smarter.apps.backoffice.prompt.progress.stream.prompt_event_stream`). Without
these views, a prompt could reuse a connection that MariaDB had closed after its ``wait_timeout``, and fail with
``(2006, "MySQL server has gone away")``. Requests from bots for ``/favicon.ico``, ``/robots.txt`` or ``/.env`` are
sufficient to cause it.

Each view in this module calls the corresponding view in :mod:`django.views.defaults`, followed by
:func:`smarter.lib.django.connections.close_thread_connections`. The URLconf of every host (:mod:`smarter.urls.console`,
:mod:`smarter.urls.api` and :mod:`smarter.urls.llmclients`) uses them as its ``handler400``, ``handler403``,
``handler404`` and ``handler500``.
"""

from collections.abc import Callable
from functools import wraps

from django.http import HttpResponse
from django.views import defaults

from smarter.lib.django.connections import close_thread_connections


def closing_connections(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    """
    Decorate an error view to close the database connections of the current thread when it returns.

    The response is already rendered at that time, so the connections are no longer needed. :func:`functools.wraps`
    preserves the signature of the view, which Django's system check for custom error handlers verifies. The docstring
    is replaced, because those of Django's error views use the ``:template:`` role of ``django.contrib.admindocs``,
    which Sphinx doesn't support.

    :param view: The error view, e.g. :func:`django.views.defaults.page_not_found`.
    :returns: The decorated view.
    """

    @wraps(view)
    def wrapper(*args, **kwargs) -> HttpResponse:
        """
        Call the error view, then close the database connections of the current thread.

        :param args: The view's positional arguments.
        :param kwargs: Its keyword arguments.
        :returns: The view's response.
        """
        try:
            return view(*args, **kwargs)
        finally:
            close_thread_connections()

    wrapper.__doc__ = (
        f":func:`{view.__module__}.{view.__qualname__}`, closing the current thread's database "
        "connections when it returns."
    )
    return wrapper


bad_request = closing_connections(defaults.bad_request)
"""The ``handler400`` view, based on :func:`django.views.defaults.bad_request`."""

permission_denied = closing_connections(defaults.permission_denied)
"""The ``handler403`` view, based on :func:`django.views.defaults.permission_denied`."""

page_not_found = closing_connections(defaults.page_not_found)
"""The ``handler404`` view, based on :func:`django.views.defaults.page_not_found`."""

server_error = closing_connections(defaults.server_error)
"""The ``handler500`` view, based on :func:`django.views.defaults.server_error`."""

__all__ = [
    "bad_request",
    "closing_connections",
    "page_not_found",
    "permission_denied",
    "server_error",
]
