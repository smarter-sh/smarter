"""
Django configuration: how Django loads the Docs app.

The Docs app contains the platform's public reference pages, for people who write manifests or call the API. Every
installation serves its own, so they always describe the version that is running. The app also answers a few requests
that any web server receives, such as ``/robots.txt`` and Kubernetes' health checks, and contains the
``generate_example_manifests`` command.

:class:`DocsConfig` registers the app. The app has no models, and connects no signal receivers of its own.
"""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class DocsConfig(SmarterAppConfig):
    """
    The Django app configuration that registers the Docs app, whose public pages show how to write manifests.

    Django creates one instance when a process starts. The app is part of the platform's core, so it has no setting that
    disables it, and it has no SAM kind of its own. Its ``ready()`` method is inherited from
    :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`. The app has no signal receivers to connect.
    """

    name = f"smarter.apps.core.{namespace}"
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
