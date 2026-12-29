"""The Interview app's signal receivers: they log the prompts that an Interview answers, and refresh its list page."""

from typing import Optional

from django.dispatch import receiver

from smarter.apps.backoffice.harness.utils import prompt_id
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.listview_cache import connect_listview_cache

from .signals import interview_turn_answered


def should_log(level):
    """
    Return whether the receivers write to the log, which the ``RECEIVER_LOGGING`` waffle switch turns on.

    :param level: The level of the message. Unused: the switch applies to every level that the logger may suppress.
    :returns: True if the switch is on.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.RECEIVER_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)

# the list view's cached pages are stale when the resources that it shows change: an Interview, or an LLMClient that
# starts or stops using one, which decides whether it may be deleted. See smarter.apps.core.account.api.web.listview.
connect_listview_cache("Interview", "interview.Interview", "llmclient.LLMClient")


@receiver(interview_turn_answered, dispatch_uid="interview_turn_answered")
def handle_interview_turn_answered(sender, prompt: Optional[Prompt], step: Optional[str], **kwargs):
    """
    Log, at INFO, a prompt that the LLMClient's Interview answered without the LLM.

    :param sender: The object that sent the signal.
    :param prompt: The prompt.
    :param step: The step that the answer asks, or None for the Interview's result.
    :param kwargs: Other signal arguments, unused.
    """
    if step is None:
        logger.info("prompt %s: the Interview answered with its result", prompt_id(prompt))
        return
    logger.info("prompt %s: the Interview answered with its step %s", prompt_id(prompt), step)
