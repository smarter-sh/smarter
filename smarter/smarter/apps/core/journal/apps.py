"""
Django configuration: how Django loads the Journal app.

The app keeps the platform's audit log, a record of each request to the Smarter API and of its answer. It is a core app,
and has no feature flag. Whether requests are recorded is decided by the ``ENABLE_JOURNAL`` waffle switch, which an
operator can change while the platform runs, and which is on by default.
"""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class JournalConfig(SmarterAppConfig):
    """
    Registers the Journal app with Django, under the name that people see in the Django admin.

    Django creates one instance when a process starts, and calls its ``ready()``, which
    :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig` implements. It imports
    :mod:`smarter.apps.core.journal.receivers`, which connects the receivers that log what happens to the journal.
    Without them, an entry that couldn't be saved would leave no trace.

    **Fields**

    - ``name``: the app's module.
    - ``verbose_name``: the platform's brand and the word Journal, in the reader's language.
    """

    name = f"smarter.apps.core.{namespace}"
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
