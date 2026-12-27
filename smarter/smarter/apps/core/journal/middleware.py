"""
Request timing: the middleware that records when a request arrives, so that the journal can say how long it took.

A user complains that the platform is slow. The journal answers whether it was, because each entry has the duration of
its request in ``SAMJournal.duration_ms``. An entry is made at the end, when the response is ready, so the time of
arrival must have been recorded at the beginning.

**How it works**

1. :class:`SmarterRequestTimerMiddleware` is the first in ``settings.MIDDLEWARE``. It sets the current time on the
   request, as :data:`REQUEST_STARTED_ATTRIBUTE`.
2. The other middleware and the view do their work.
3. :func:`~smarter.apps.core.journal.http.journal_duration_ms` reads the time with :func:`request_started`, and
   calculates the duration when the journaled response is built.

**What the duration includes**

It includes the rest of the middleware, e.g. the authentication, and the view. It excludes the response's way back
through the middleware, and the network. A request that Smarter makes for itself doesn't pass through the middleware,
and is timed by its :func:`~smarter.apps.core.journal.context.journal_context` instead.
"""

import time
from typing import Optional

from django.http import HttpRequest
from django.utils.deprecation import MiddlewareMixin

REQUEST_STARTED_ATTRIBUTE = "smarter_request_started"
"""The request attribute that holds when the request started, from :func:`time.monotonic`."""


def request_started(request: HttpRequest) -> Optional[float]:
    """
    Return when a request arrived, as the middleware recorded it.

    :param request: The request, either Django's or Django REST Framework's, which wraps Django's.
    :returns: The time, from :func:`time.monotonic`, or None for a request that didn't pass through the middleware, e.g.
        one that Smarter made for itself.
    """
    started = getattr(request, REQUEST_STARTED_ATTRIBUTE, None)
    return started


class SmarterRequestTimerMiddleware(MiddlewareMixin):
    """
    Records the time at which each request arrives, from which its journal entry gets its duration.

    Django creates one instance when it starts, and calls :meth:`process_request` for every request, whether or not it
    will be journaled. It must remain the first in ``settings.MIDDLEWARE``: the time that any middleware before it takes
    would be missing from the duration.

    The time is from :func:`time.monotonic`, which a change of the server's clock doesn't affect. Read it with
    :func:`request_started`.
    """

    def process_request(self, request: HttpRequest) -> None:
        """
        Set the current time on the request, as its :data:`REQUEST_STARTED_ATTRIBUTE`.

        :param request: The request.
        :returns: None, so that Django continues with the next middleware.
        """
        setattr(request, REQUEST_STARTED_ATTRIBUTE, time.monotonic())


__all__ = [
    "REQUEST_STARTED_ATTRIBUTE",
    "SmarterRequestTimerMiddleware",
    "request_started",
]
