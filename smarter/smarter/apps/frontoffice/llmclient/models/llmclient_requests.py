"""The LLMClientRequests model, which records the requests to an LLMClient's prompt API."""

from django.db import models

from smarter.lib import json, logging
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .llmclient import LLMClient

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])


class LLMClientRequests(TimestampedModel):
    """
    A request to an LLMClient's prompt API.

    The :func:`~smarter.apps.frontoffice.llmclient.tasks.create_llmclient_request.create_llmclient_request` Celery task
    saves one for each call. The configuration API includes a session's requests in its history when the caller asks for
    diagnostics.

    .. code-block:: python

        requests = LLMClientRequests.objects.filter(session_key=session_key).order_by("-id")
    """

    class Meta:
        verbose_name_plural = "LLMClient Requests History"

    #: The LLMClient that was called.
    llmclient = models.ForeignKey(LLMClient, on_delete=models.CASCADE)

    #: The request's body.
    request = models.JSONField(
        blank=True,
        null=True,
        encoder=json.SmarterJSONEncoder,
    )

    #: The key of the chat session that the request belongs to. It is indexed, because a session's requests are read by
    #: its key, e.g. by the configuration API for the CLI.
    session_key = models.CharField(max_length=255, blank=True, null=True, db_index=True)

    #: Whether the row summarizes several requests. Reserved: no code creates such a row yet.
    is_aggregation = models.BooleanField(default=False, blank=True, null=True)


__all__ = [
    "LLMClientRequests",
]
