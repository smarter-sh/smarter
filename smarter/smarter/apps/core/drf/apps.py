"""
Django configuration: how Django loads the API Keys app.

The app gives programs access to Smarter. It defines the API key,
:class:`~smarter.apps.core.drf.models.SmarterAuthToken`, the middleware that authenticates a request with one, and the
ways to manage keys: the web console, manifests, ``manage.py`` and the Django admin. Its name, ``drf``, stands for
Django REST Framework, on whose token authentication it is built.

Django creates a :class:`DrfConfig` when a process starts, and calls its ``ready()`` method after it has loaded the
models of every app. The method registers the broker of API key manifests, provides the function that issues a student's
key to the other core apps, and connects the app's signal receivers.
"""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from smarter_types import SAMKinds

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.apps.core.platform.services import ISSUE_STUDENT_API_KEY
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class DrfConfig(SmarterAppConfig):
    """
    The configuration of the API Keys app, of which Django creates one instance in each process.

    The class only declares what the app contributes to the platform. Its base class,
    :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`, does the work in ``ready()``:

    - :attr:`sam_brokers`: the brokers that apply manifests of the kind ``AuthToken``, and of its deprecated name
      ``SmarterAuthToken``.
    - :attr:`services`: the function that issues an API key to a student. ``manage.py create_user``, in the Account app,
      needs it. The Account app can't import it, because this app is built on that one.
    - :attr:`ready_modules`: the receivers that keep the cached API keys current.
    """

    name = f"smarter.apps.core.{namespace}"
    sam_brokers = {
        SAMKinds.AUTH_TOKEN_V2.value: "smarter.apps.core.drf.manifest.brokers.auth_token.SAMAuthTokenBroker",
        SAMKinds.AUTH_TOKEN.value: "smarter.apps.core.drf.manifest.brokers.smarter_auth_token.SAMSmarterAuthTokenBroker",
    }
    """
    The broker of each of the app's SAM kinds, as a dotted path.

    See :mod:`smarter.apps.core.platform.sam.registry`.
    """
    services = {
        ISSUE_STUDENT_API_KEY: "smarter.apps.core.drf.student_keys.issue_student_api_key",
    }
    """The functions that the app provides to the core apps, by name: see :mod:`smarter.apps.core.platform.services`."""
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    ready_modules = ("receivers",)
    """
    The modules to import when Django is ready, which connects their signal receivers.

    The app's receivers keep the cached API keys current. :mod:`smarter.apps.core.platform.receivers` logs the signals
    of token authentication.
    """
