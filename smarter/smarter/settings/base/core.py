"""Core Django settings: the project's paths, secret key, debug mode, hosts, url confs and entry points."""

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
ALLOWED_HOSTS = SmarterAllowedHosts(smarter_settings.allowed_hosts)
"""
A list of strings representing the host/domain names that this Django site can serve.

``smarter_settings.allowed_hosts``, plus every host under a verified custom domain, e.g. a Proxy's
``openai.llm.example.com``. See :class:`smarter.apps.core.customdomain.allowed_hosts.SmarterAllowedHosts`.

Smarter implements its own middleware to validate host names.
See smarter.apps.frontoffice.llmclient.middleware.security.SmarterSecurityMiddleware.

See:

    - https://docs.djangoproject.com/en/stable/ref/settings/#allowed-hosts
    - smarter_settings.allowed_hosts
"""

LOCAL_HOSTS = const.LOCAL_HOSTS
"""
Supplemental list of local host/domain names that this Django site can serve.

This is specicific to Smarter and not officially part of Django settings.

See: smarter.common.conf.const.LOCAL_HOSTS
"""

# Build paths inside the project like this: BASE_DIR / 'subdir'.
# This file is smarter/settings/base/core.py, below the project's root: parents[3].
PROJECT_ROOT = Path(__file__).resolve().parents[3]
"""The project's root: the directory that holds manage.py, ``/home/smarter_user/smarter`` in the containers."""

BASE_DIR = Path(os.path.join(PROJECT_ROOT, "smarter")).resolve()

# Quick-start development settings - unsuitable for production
# See https://docs.djangoproject.com/en/6.0/howto/deployment/checklist/

SECRET_KEY = (
    smarter_settings.django_secret_key.get_secret_value()
    if (
        smarter_settings.django_secret_key
        and getattr(smarter_settings.django_secret_key, "_secret_value", None) is not None
    )
    else None
)
"""
The secret key for this Django installation.

This is retrieved and validated
from smarter_settings. If not set, a random key is generated and logged as a warning in the
local environment. In every other environment, Smarter refuses to start without it. See
``smarter_settings.require_django_secret_key()``.

For production deployments the chain of custody should be:

GitHub Secrets -> GitHub Actions -> environment variable -> smarter_settings -> Django SECRET_KEY.

See:

    - https://docs.djangoproject.com/en/6.0/ref/settings/#secret-key
    - smarter_settings.django_secret_key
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
A boolean that turns on/off debug mode for Django.

This is retrieved
from smarter_settings.debug_mode.

See:

    - https://docs.djangoproject.com/en/6.0/ref/settings/#debug
    - smarter_settings.debug_mode
"""

ROOT_HOSTCONF = "smarter.hosts"
"""
The root host configuration module for django-hosts.

Smarter hosts multiple subdomains
for platform, API, and llmclient apps. These are defined in smarter.hosts.

See: https://django-hosts.readthedocs.io/en/latest/
"""

ROOT_URLCONF = "smarter.urls.console"
"""
The root URL configuration module for Smarter.

This points to smarter.urls.console,
which defines the URL patterns for the Smarter web platform console.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#root-urlconf
"""

TEST_RUNNER = "smarter.lib.unittest.runner.SmarterTestRunner"
"""Skips the tests tagged infrastructure, which use real Kubernetes and AWS, unless they are asked for."""


DEFAULT_HOST = smarter_settings.platform_subdomain
"""
The default host name for django-hosts.

This is set to the Smarter platform subdomain.

See: https://django-hosts.readthedocs.io/en/latest/
"""

WSGI_APPLICATION = "smarter.wsgi.application"
