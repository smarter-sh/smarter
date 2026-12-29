"""
The ASGI application, with which uvicorn serves the platform, locally and when deployed.

.. code-block:: console

    uvicorn smarter.asgi:application --host 0.0.0.0 --port 9357 --lifespan off

A request passes through these layers:

1. :class:`~smarter.lib.django.healthz.HealthzASGIMiddleware` answers the liveness probe, before Django.
2. Channels' ``ProtocolTypeRouter`` separates HTTP requests from WebSocket connections.
3. HTTP requests are handled by Django, whose static files are served by ``ASGIStaticFilesHandler``.
4. WebSocket connections are routed by :mod:`smarter.consumers`. They must come from an allowed host, and carry the user
   of the Django session.

**Importing the module has side effects.** It selects the settings of the environment that ``SMARTER_ENVIRONMENT``
names, sets up Django, prints the startup banner, and runs the startup checks
(:mod:`smarter.apps.core.infrastructure.startup`). Django must be set up before anything imports a model, so some
imports follow it.

See https://docs.djangoproject.com/en/6.0/howto/deployment/asgi/ and
https://channels.readthedocs.io/en/stable/deploying.html.
"""

import os
from concurrent.futures import ThreadPoolExecutor

from channels.auth import AuthMiddlewareStack
from channels.routing import ProtocolTypeRouter, URLRouter
from channels.security.websocket import AllowedHostsOriginValidator
from django.conf import settings
from django.contrib.staticfiles.handlers import ASGIStaticFilesHandler
from django.core.asgi import get_asgi_application

from .common.conf import smarter_settings
from .common.helpers.startup_banner import print_startup_banner
from .lib import logging
from .lib.django.healthz import HealthzASGIMiddleware

os.environ["DJANGO_SETTINGS_MODULE"] = "smarter.settings." + smarter_settings.environment


# Django must be set up, with its app registry populated, before anything imports a model, so
# the WebSocket consumers, whose modules do, are imported after this. See the Channels docs.
django_asgi_app = get_asgi_application()
"""Django's own ASGI application."""

static_asgi_app = ASGIStaticFilesHandler(django_asgi_app)
"""Django's application, preceded by a handler that serves the static files."""

from . import consumers  # noqa: E402  pylint: disable=wrong-import-position
from .apps.core.infrastructure.startup import (  # noqa: E402  pylint: disable=wrong-import-position
    WEB_SERVER_CHECKS,
    run_startup_checks,
)

websocket_application = AllowedHostsOriginValidator(AuthMiddlewareStack(URLRouter(consumers.urlpatterns)))
"""The application of WebSocket connections, which checks their origin and finds the session's user."""


# the liveness probe, /healthz/, is answered before Django, so that it says whether the process is
# alive, not whether its middleware's Redis and database are. See smarter.lib.django.healthz.
application = HealthzASGIMiddleware(
    ProtocolTypeRouter(
        {
            "http": static_asgi_app,
            "websocket": websocket_application,
        }
    )
)
"""The ASGI application, which uvicorn runs."""

logger = logging.getSmarterLogger(__name__)
logger.debug("smarter is using django.core.asgi with ASGIStaticFilesHandler for static files.")
logger.debug("ASGI application: %s", application)
logger.debug("static_root: %s", settings.STATIC_ROOT)
logger.debug("DJANGO_SETTINGS_MODULE: %s", os.getenv("DJANGO_SETTINGS_MODULE"))

print_startup_banner()

# the settings checked AWS as they loaded. The rest is checked here, once Django is set up.
# uvicorn imports this module inside its event loop, where Django refuses to query the database
# (SynchronousOnlyOperation), so the checks run in a thread of their own, which has no event loop.
with ThreadPoolExecutor(max_workers=1, thread_name_prefix="startup-checks") as executor:
    startup_checks = executor.submit(run_startup_checks, WEB_SERVER_CHECKS)
    startup_checks.result()

__all__ = ["application"]
