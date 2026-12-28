"""
The WSGI application, which only Django's ``runserver`` command uses.

``settings.WSGI_APPLICATION`` names it, because ``runserver`` requires one. The platform itself is served by uvicorn,
with the ASGI application in :mod:`smarter.asgi`, because it has WebSockets, which WSGI doesn't support.

Django's application is wrapped in WhiteNoise, which serves the static files from ``settings.STATIC_ROOT``. Importing
the module selects the settings of the environment that ``SMARTER_ENVIRONMENT`` names, and sets up Django.

See https://docs.djangoproject.com/en/6.0/howto/deployment/wsgi/.
"""

import os

from django.conf import settings
from django.core.wsgi import get_wsgi_application
from whitenoise import WhiteNoise

from .common.conf import smarter_settings
from .lib import logging

os.environ["DJANGO_SETTINGS_MODULE"] = "smarter.settings." + smarter_settings.environment

application = get_wsgi_application()
application = WhiteNoise(application, root=settings.STATIC_ROOT)
"""The WSGI application, which serves the static files too."""

logging.basicConfig(level=smarter_settings.log_level)
logger = logging.getSmarterLogger(__name__)
logger.debug("smarter is using django.core.wsgi with WhiteNoise for static files.")
logger.debug("WSGI application: %s", application)
logger.debug("DJANGO_SETTINGS_MODULE: %s", os.getenv("DJANGO_SETTINGS_MODULE"))
logger.debug("static_root: %s", settings.STATIC_ROOT)

__all__ = ["application"]
