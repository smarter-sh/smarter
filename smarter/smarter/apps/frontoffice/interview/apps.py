"""The Django configuration of the Interview app."""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from smarter_types import SAMKinds

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class InterviewConfig(SmarterAppConfig):
    """
    The Django configuration of the Interview app: its name, the broker of its SAM kind, and its receivers.

    ``smarter_settings.app_interview_enable`` turns the app on and off. See
    :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.frontoffice.{namespace}"
    sam_brokers = {
        SAMKinds.INTERVIEW.value: "smarter.apps.frontoffice.interview.manifest.brokers.interview.SAMInterviewBroker",
    }
    """The brokers of the app's SAM kinds: see :mod:`smarter.apps.core.platform.sam.registry`."""
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    enabled_setting = "app_interview_enable"
    ready_modules = ("receivers",)
    """The modules that :meth:`ready` imports: the signal receivers, which invalidate the list's cached pages."""
