"""
The Django app configuration of the prompt app, which records and serves chat sessions.

It registers the broker of the kind Prompt, and provides the core apps with the number of a user's chat sessions.
"""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from smarter_types import SAMKinds

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.apps.core.platform.services import CHAT_SESSION_COUNT
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class PromptConfig(SmarterAppConfig):
    """Django app configuration of the Prompt app.

    See :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.backoffice.{namespace}"
    sam_brokers = {
        SAMKinds.PROMPT.value: "smarter.apps.backoffice.prompt.manifest.brokers.prompt.SAMPromptBroker",
    }
    """The brokers of the app's SAM kinds: see :mod:`smarter.apps.core.platform.sam.registry`."""
    services = {
        CHAT_SESSION_COUNT: "smarter.apps.backoffice.prompt.chat_sessions.chat_session_count",
    }
    """The functions that the app provides to the core apps: see :mod:`smarter.apps.core.platform.services`."""
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    ready_modules = ("progress", "receivers", "signals")
