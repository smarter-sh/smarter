"""
The Django settings that all environments share.

The module of each environment, e.g. :mod:`smarter.settings.prod`, imports all names of this package and then adds its
own settings. Most values come from ``smarter_settings``, the typed and validated configuration of the platform. See
:mod:`smarter.common.conf`.

The settings are grouped by subject, one module each:

- :mod:`~smarter.settings.base.core`: paths, secret key, debug mode, hosts, url confs
- :mod:`~smarter.settings.base.cors`: Cross-Origin Resource Sharing
- :mod:`~smarter.settings.base.security`: CSRF and session cookies, the TLS proxy header, silenced checks
- :mod:`~smarter.settings.base.storage`: media and static files, AWS S3
- :mod:`~smarter.settings.base.cache`: Redis, the caches, ``@cache_results``, sessions
- :mod:`~smarter.settings.base.celery`: the Celery broker, RedBeat, the workers' limits
- :mod:`~smarter.settings.base.apps`: installed apps, middleware, templates
- :mod:`~smarter.settings.base.db`: the platform's database
- :mod:`~smarter.settings.base.auth`: authentication backends, social auth, password validators
- :mod:`~smarter.settings.base.i18n`: languages, message catalogs, time zone
- :mod:`~smarter.settings.base.csp`: the Content Security Policy
- :mod:`~smarter.settings.base.drf`: Django REST Framework
- :mod:`~smarter.settings.base.knox`: Knox's authentication tokens
- :mod:`~smarter.settings.base.taggit`: django-taggit's tags
- :mod:`~smarter.settings.base.waffle`: django-waffle's feature switches
- :mod:`~smarter.settings.base.logs`: the logging configuration
- :mod:`~smarter.settings.base.smtp`: outgoing email

The modules are imported in an order that their dependencies need: :mod:`~smarter.settings.base.core`
first, :mod:`~smarter.settings.base.storage` before :mod:`~smarter.settings.base.csp`, which reads
``STATIC_URL``, and :mod:`~smarter.settings.base.logs`, which applies the logging configuration, near
the end.

Notes:

- For more information on Django settings, see the `Django settings topic guide <https://docs.djangoproject.com/en/6.0/topics/settings/>`_.
- For the full list of settings and their values, see the `Django settings reference <https://docs.djangoproject.com/en/6.0/ref/settings/>`_.
"""

import sys
from typing import TYPE_CHECKING

# isort: off
from .core import *
from .cors import *
from .security import *
from .storage import *
from .cache import *
from .celery import *
from .apps import *
from .db import *
from .auth import *
from .i18n import *
from .csp import *
from .drf import *
from .knox import *
from .taggit import *
from .waffle import *
from .logs import *
from .smtp import *

# isort: on

# mcdaniel: mypy can't evaluate a computed __all__, and would then treat a star import of this
# package as importing nothing. It skips this block, and exports every public name.
if not TYPE_CHECKING:
    __all__ = [
        name
        for name, value in globals().items()
        if name.isupper()
        and not name.startswith("_")
        and not hasattr(value, "__file__")
        and not callable(value)
        and value is not sys.modules[__name__]
    ]  # type: ignore[reportUnsupportedDunderAll]
