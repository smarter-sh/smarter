"""
Notes when each request started, so that its journal entry can say how long it took.

A journal entry is made when the response is, which is too late to know when the request arrived. This middleware is the
first in ``settings.MIDDLEWARE``, and sets :data:`REQUEST_STARTED_ATTRIBUTE` on the request, which
:class:`~smarter.apps.core.journal.http.SmarterJournaledJsonResponse` reads for ``SAMJournal.duration_ms``. So an entry's
time includes the rest of the middleware, e.g. the authentication, but not the response's way back through it, nor
the network.
"""

import time
from typing import Optional

from django.http import HttpRequest
from django.utils.deprecation import MiddlewareMixin

REQUEST_STARTED_ATTRIBUTE = "smarter_request_started"
"""The request attribute that holds when the request started, from :func:`time.monotonic`."""


def request_started(request: HttpRequest) -> Optional[float]:
    """
    When a request started, as the middleware noted it.

    :param request: The request, a Django or a Django REST framework one.
    :returns: The time, from :func:`time.monotonic`, or None for a request that didn't pass through the middleware,
        e.g. one that Smarter made for itself.
    """
    started = getattr(request, REQUEST_STARTED_ATTRIBUTE, None)
    return started


class SmarterRequestTimerMiddleware(MiddlewareMixin):
    """Note when each request started."""

    def process_request(self, request: HttpRequest) -> None:
        """
        Set the request's :data:`REQUEST_STARTED_ATTRIBUTE`.

        :param request: The request.
        :returns: None, so that the request continues.
        """
        setattr(request, REQUEST_STARTED_ATTRIBUTE, time.monotonic())


__all__ = [
    "REQUEST_STARTED_ATTRIBUTE",
    "SmarterRequestTimerMiddleware",
    "request_started",
]
