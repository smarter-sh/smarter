"""The model that links a Proxy to the Guardrails that screen its requests, and their answers."""

from django.db import models

from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.lib import logging
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .proxy import Proxy

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.GUARDRAIL_LOGGING])


class ProxyGuardrails(TimestampedModel):
    """
    The Guardrails that screen the requests that a Proxy relays, and the provider's answers.

    Each record links a Proxy to a :class:`~smarter.apps.backoffice.guardrail.models.Guardrail`, as listed in the Proxy
    manifest's ``spec.guardrails``. On each request, the linked, active guardrails run on the caller's latest
    message before it is sent to the provider, and on the provider's answer before it is returned to the caller,
    in order of their priority. See :mod:`smarter.apps.backoffice.proxy.guardrails`.

    **Usage Example**

    .. code-block:: python

        ProxyGuardrails.objects.create(proxy=my_proxy, guardrail=my_guardrail)
        guardrails = ProxyGuardrails.guardrails_for(my_proxy)
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Proxy Guardrails"
        constraints = [
            models.UniqueConstraint(fields=["proxy", "guardrail"], name="proxy_proxyguardrails_unique"),
        ]

    proxy = models.ForeignKey(Proxy, on_delete=models.CASCADE)
    """The Proxy whose traffic the guardrail screens."""

    guardrail = models.ForeignKey(
        Guardrail,
        on_delete=models.CASCADE,
        related_name="proxy_guardrails",
        help_text="The Guardrail.",
    )

    def __str__(self) -> str:
        """
        Return the ids of the Proxy and of the Guardrail.

        :returns: The text, e.g. ``12 34``.
        """
        return f"{self.proxy_id} {self.guardrail_id}"  # type: ignore[attr-defined]

    @classmethod
    def guardrails_for(cls, proxy: Proxy) -> list[Guardrail]:
        """
        Return the active Guardrails of a Proxy, in order of their priority and then their id.

        :param proxy: The Proxy.
        :returns: The Guardrails.
        """
        links = (
            cls.objects.filter(proxy=proxy, guardrail__is_active=True)
            .select_related("guardrail", "guardrail__user_profile__user")
            .order_by("guardrail__priority", "guardrail__id")
        )
        guardrails = [link.guardrail for link in links]
        return guardrails


__all__ = [
    "ProxyGuardrails",
]
