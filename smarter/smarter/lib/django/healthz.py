"""
ASGI middleware that responds to the liveness probe, ``/healthz/``, before the request reaches Django.

Kubernetes restarts a pod whose liveness probe fails. The probe should therefore verify only that the server process is
running and its event loop is responsive. A Django view would also depend on the middleware stack, which reads the
session from Redis and the user from the database. If either were slow, Kubernetes would restart healthy pods, and
transfer their load to the others.

The readiness probe, ``/readiness/``, verifies that the pod can serve requests. It is a Django view. Kubernetes stops
routing traffic to a pod whose readiness probe fails, but doesn't restart it.

The probes are configured in ``helm/charts/smarter/templates/deployment-api.yaml``.
"""

from asgiref.typing import (
    ASGI3Application,
    ASGIReceiveCallable,
    ASGISendCallable,
    HTTPResponseBodyEvent,
    HTTPResponseStartEvent,
    Scope,
)

HEALTHZ_PATHS = frozenset({"/healthz", "/healthz/"})
"""The paths of the liveness probe."""


class HealthzASGIMiddleware:
    """
    Respond to health checks with ``200 OK``, without running Django.

    ``GET`` and ``HEAD`` requests for ``/healthz/`` are answered here. All other requests are forwarded to the
    application.

    .. code-block:: python

        application = HealthzASGIMiddleware(get_asgi_application())
    """

    def __init__(self, app: ASGI3Application):
        """
        Initialize the middleware.

        :param app: The ASGI application to wrap.
        """
        self.app = app

    async def __call__(self, scope: Scope, receive: ASGIReceiveCallable, send: ASGISendCallable) -> None:
        """
        Handle an ASGI connection.

        :param scope: The connection scope.
        :param receive: The callable that receives events from the client.
        :param send: The callable that sends events to the client.
        """
        if scope["type"] == "http" and scope["path"] in HEALTHZ_PATHS and scope["method"] in ("GET", "HEAD"):
            # a HEAD response has the GET response's headers, without its body.
            if scope["method"] == "GET":
                body = b"OK"
            else:
                body = b""
            # trailers and more_body are False, the ASGI spec's defaults, which the TypedDicts require.
            start: HTTPResponseStartEvent = {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"text/plain"), (b"content-length", b"2")],
                "trailers": False,
            }
            await send(start)
            response_body: HTTPResponseBodyEvent = {"type": "http.response.body", "body": body, "more_body": False}
            await send(response_body)
            return
        await self.app(scope, receive, send)
