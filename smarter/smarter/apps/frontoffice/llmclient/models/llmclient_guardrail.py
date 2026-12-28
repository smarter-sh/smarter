"""The LLMClientGuardrails model, which links an LLMClient to its Guardrails."""

from django.db import models

from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.lib import logging
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .llmclient import LLMClient

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.GUARDRAIL_LOGGING])


class LLMClientGuardrails(TimestampedModel):
    """
    A link from an LLMClient to a Guardrail, which screens its prompts and their answers.

    The links are the entries of the manifest's ``spec.guardrails``. For each prompt, a
    :class:`~smarter.apps.backoffice.guardrail.services.pipeline.GuardrailPipeline` runs the active ones in order of
    priority.

    .. code-block:: python

        LLMClientGuardrails.objects.create(llmclient=llmclient, guardrail=guardrail)
        guardrails = LLMClientGuardrails.guardrails_for(llmclient)
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "LLMClient Guardrails"
        constraints = [
            models.UniqueConstraint(fields=["llmclient", "guardrail"], name="llmclient_llmclientguardrails_unique"),
        ]

    #: The LLMClient that the Guardrail protects.
    llmclient = models.ForeignKey(LLMClient, on_delete=models.CASCADE)

    #: The Guardrail.
    guardrail = models.ForeignKey(
        Guardrail,
        on_delete=models.CASCADE,
        related_name="llmclient_guardrails",
        help_text="The Guardrail.",
    )

    @classmethod
    def guardrails_for(cls, llmclient: LLMClient) -> list[Guardrail]:
        """
        Return the active Guardrails of an LLMClient, in order of priority, then id.

        :param llmclient: The LLMClient.
        :returns: The Guardrails, with their owners loaded.
        """
        return [
            link.guardrail
            for link in cls.objects.filter(llmclient=llmclient, guardrail__is_active=True)
            .select_related("guardrail", "guardrail__user_profile__user")
            .order_by("guardrail__priority", "guardrail__id")
        ]


__all__ = [
    "LLMClientGuardrails",
]
