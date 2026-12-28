"""The LLMClientExtensions model, which links an LLMClient to its Extensions."""

from django.db import models

from smarter.apps.backoffice.llmtool.models import Extension
from smarter.lib import logging
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .llmclient import LLMClient

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])


class LLMClientExtensions(TimestampedModel):
    """
    A link from an LLMClient to an Extension, whose tools it offers the LLM.

    The links are the entries of the manifest's ``spec.extensions``, which lists Extensions by slug. Each prompt
    includes the tools of the linked Extensions that are enabled and available to the LLMClient's account.

    .. code-block:: python

        LLMClientExtensions.objects.create(llmclient=llmclient, extension=weather)
        extensions = LLMClientExtensions.extensions_for(llmclient)
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "LLMClient Extensions"
        constraints = [
            models.UniqueConstraint(fields=["llmclient", "extension"], name="llmclient_llmclientextensions_unique"),
        ]

    #: The LLMClient that offers the tools.
    llmclient = models.ForeignKey(LLMClient, on_delete=models.CASCADE)

    #: The Extension that provides the tools.
    extension = models.ForeignKey(
        Extension,
        on_delete=models.CASCADE,
        related_name="llmclient_extensions",
        help_text="The Extension.",
    )

    @classmethod
    def extensions_for(cls, llmclient: LLMClient) -> list[Extension]:
        """
        Return the Extensions of an LLMClient, in order of slug, with their installed versions.

        The versions' archives are deferred, because
        :func:`~smarter.apps.backoffice.llmtool.extension.loader.load_version` reads an archive only the first time that
        a process loads it.

        :param llmclient: The LLMClient.
        :returns: The Extensions, including disabled ones.
        """
        return [
            link.extension
            for link in cls.objects.filter(llmclient=llmclient)
            .select_related("extension", "extension__installed_version", "extension__installed_version__extension")
            .defer("extension__installed_version__archive")
            .order_by("extension__slug")
        ]


__all__ = [
    "LLMClientExtensions",
]
