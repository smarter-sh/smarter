"""
Core Django settings: paths, secret key, debug mode, hosts and url configurations.

The other modules in this package import :data:`BASE_DIR` and :data:`PROJECT_ROOT` from here, so this module is imported
first.

One installation serves several kinds of hosts, i.e. the web console, the api, and each deployed LLMClient. django-hosts
selects the url configuration for the host of a request. See :data:`ROOT_HOSTCONF`.
"""

import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

from smarter.__version__ import __version__ as smarter_version
from smarter.apps.core.customdomain.allowed_hosts import SmarterAllowedHosts
from smarter.common.conf import const, smarter_settings
from smarter.common.conf.env import is_missing_value
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)

load_dotenv()

logger.debug("Smarter version: %s", smarter_version)


APPEND_SLASH = True
"""
Redirect a request whose url matches no pattern to the same url with a trailing slash, if that one matches.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#append-slash
"""

ALLOWED_HOSTS = SmarterAllowedHosts(smarter_settings.allowed_hosts)
"""
The host names that the platform serves.

They are ``smarter_settings.allowed_hosts``, and every host under a verified custom domain, e.g. a Proxy's
``openai.llm.example.com``. See :class:`~smarter.apps.core.customdomain.allowed_hosts.SmarterAllowedHosts`. The hosts of
deployed LLMClients aren't in the list.
:class:`~smarter.apps.frontoffice.llmclient.middleware.security.SmarterSecurityMiddleware` accepts those.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#allowed-hosts
"""

LOCAL_HOSTS = const.LOCAL_HOSTS
"""
The hosts of the local environment, from :data:`smarter.common.conf.const.LOCAL_HOSTS`.

It is a setting of Smarter, not of Django. :mod:`smarter.settings.local` creates ``CSRF_TRUSTED_ORIGINS`` from it.
"""

PROJECT_ROOT = Path(__file__).resolve().parents[3]
"""
The directory that contains ``manage.py``, which is ``/home/smarter_user/smarter`` in the containers.

This file is ``smarter/settings/base/core.py`` in that directory, so the root is the fourth of its parent directories,
``parents[3]``.
"""

BASE_DIR = Path(os.path.join(PROJECT_ROOT, "smarter")).resolve()
"""
The directory of the ``smarter`` Python package, which contains ``apps``, ``templates``, ``static`` and ``locale``.

Create other paths from it, e.g. ``BASE_DIR / "templates"``.
"""

SECRET_KEY = (
    smarter_settings.django_secret_key.get_secret_value()
    if (
        smarter_settings.django_secret_key
        and getattr(smarter_settings.django_secret_key, "_secret_value", None) is not None
    )
    else None
)
"""
The key with which Django signs sessions, password reset links and other data, from ``DJANGO_SECRET_KEY``.

In the local environment, a random key is generated if none is set, and signed data becomes invalid when the server
restarts. In every other environment, Smarter doesn't start without a key. Placeholders are never used as the key,
because they are published in this repository. See ``smarter_settings.require_django_secret_key()``.

It is a credential and must not be logged.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#secret-key
"""

smarter_settings.require_django_secret_key()

# A placeholder such as SET-ME-PLEASE is published in this repository, so it is never
# used as a key. smarter_settings already generates a key when SECRET_KEY is unset,
# but not when it is set to a placeholder.
if is_missing_value(SECRET_KEY):
    SECRET_KEY = secrets.token_hex(32)
    logger.warning("SECRET_KEY not set. Using a randomized value.")

logger.debug("PROJECT_ROOT: %s", PROJECT_ROOT)
logger.debug("BASE_DIR: %s", BASE_DIR)


DEBUG = smarter_settings.debug_mode
"""
Whether Django runs in debug mode, from ``smarter_settings.debug_mode``.

In debug mode, Django's error pages contain the traceback and local variables. It must be False on a platform that
others can reach.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#debug
"""

ROOT_HOSTCONF = "smarter.hosts"
"""
The module that maps host names to url configurations, for django-hosts.

See :mod:`smarter.hosts` and https://django-hosts.readthedocs.io/en/latest/.
"""

ROOT_URLCONF = "smarter.urls.console"
"""
The url configuration of the web console.

It applies unless django-hosts selects another one for the host of the request, e.g. :mod:`smarter.urls.api`.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#root-urlconf
"""

TEST_RUNNER = "smarter.tests.runner.SmarterTestRunner"
"""
The test runner, which skips the tests that use real Kubernetes and AWS resources unless they are requested.

These tests have the tag ``infrastructure``. The runner can also execute one shard of the test suite. See
:class:`smarter.tests.runner.SmarterTestRunner`.
"""


DEFAULT_HOST = smarter_settings.platform_subdomain
"""
The name of the host pattern in :mod:`smarter.hosts` that applies if no pattern matches the request's host.

It is that of the web console, ``smarter_settings.platform_subdomain``.

See: https://django-hosts.readthedocs.io/en/latest/
"""

WSGI_APPLICATION = "smarter.wsgi.application"
"""
The WSGI application, which Django's ``runserver`` command uses.

The platform itself doesn't use it. uvicorn runs the ASGI application in :mod:`smarter.asgi`, locally and when deployed.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#wsgi-application
"""
