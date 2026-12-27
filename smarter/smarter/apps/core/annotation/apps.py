"""
Django configuration: how Django loads the Annotation app.

Annotations are the notes that other software attaches to Smarter's resources. They have to disappear when their
resource does, and a cached copy has to be discarded when one of them changes. Signal receivers do both, and Django
connects a receiver only when its module is imported.

:class:`AnnotationConfig` ensures that :mod:`smarter.apps.core.annotation.receivers` is imported once, when a process
starts. The app has no pages or URLs of its own. Other apps read and write annotations through their resources.
"""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class AnnotationConfig(SmarterAppConfig):
    """
    The Django app configuration that registers the Annotation app, and connects its signal receivers.

    Django creates one instance at startup. Its ``ready()`` method, which it inherits from
    :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`, imports the modules in ``ready_modules``.
    Importing :mod:`smarter.apps.core.annotation.receivers` connects the receivers that delete a deleted resource's
    annotations and invalidate the cached ones.
    """

    name = f"smarter.apps.core.{namespace}"
    label = "annotation"
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    ready_modules = ("receivers",)
