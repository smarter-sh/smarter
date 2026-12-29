# pylint: disable=W0613,C0302
"""The view of the base url of an LLMClient's sandbox: :class:`PromptSandboxView`."""

from django.http import (
    HttpRequest,
    HttpResponseNotFound,
)

from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django import waffle


def should_log(level):
    """
    Return whether the module's DEBUG and INFO messages are logged.

    :param level: The message's level, which is ignored.
    :returns: True if the ``PROMPT_LOGGING`` waffle switch is on.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.PROMPT_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


def should_log_verbose(level):
    """
    Return whether the module's verbose messages are logged.

    :param level: The message's level, which is ignored.
    :returns: True if ``smarter_settings.verbose_logging`` is on.
    """
    return smarter_settings.verbose_logging


verbose_logger = logging.getSmarterLogger(__name__, condition_func=should_log_verbose)


class PromptSandboxView(SmarterAuthenticatedNeverCachedWebView):
    """
    The view of ``/workbench/llm-clients/<hashed_id>/``, which serves nothing itself.

    The url exists so that ``LLMClient.sandbox_url`` can be reversed. The workbench's pages are under it, at
    ``prompt/``, ``config/`` and ``manifest/``, and have views of their own.
    """

    @property
    def formatted_class_name(self) -> str:
        """
        Return the view's name and id, formatted for messages.

        :returns: The name, with the module's path.
        """
        class_name = f"{__name__}.{PromptSandboxView.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    def dispatch(self, request: HttpRequest, *args, **kwargs):
        """
        Return 404 for every request: the sandbox has no Django view of its own.

        :param request: The request.
        :param args: Unused positional arguments.
        :param kwargs: Unused keyword arguments.
        :returns: An ``HttpResponseNotFound``.
        """
        return HttpResponseNotFound()
