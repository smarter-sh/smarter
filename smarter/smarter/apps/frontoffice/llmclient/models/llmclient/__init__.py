"""
The :class:`LLMClient` model.

It combines the abstract models of this package. Each of them defines one aspect of an LLMClient, including its database
fields:

- ``provider``: the LLM that answers prompts, and its default settings.
- ``chat_app``: the content and appearance of the chat, and the web pages that may embed it.
- ``access``: who may read and prompt the LLMClient, how its end users are authenticated, and what the LLM may do.
- ``hosts`` and ``urls``: the hosts at which the LLMClient answers, and its pages and APIs on the platform.
- ``deployment``: the status of its DNS record and TLS certificate, and the signals that start each step.
- ``cloning``: copying it, together with its links to other resources.
- ``caching``: its cached lookups.
"""

from django.db import models

from .access import LLMClientAccess
from .caching import LLMClientCaching
from .chat_app import LLMClientChatApp
from .cloning import LLMClientCloning
from .deployment import LLMClientDeployment
from .provider import (
    LLMClientProvider,
    validate_provider,
)


# pylint: disable=too-many-ancestors
class LLMClient(
    LLMClientDeployment,
    LLMClientProvider,
    LLMClientChatApp,
    LLMClientAccess,
    LLMClientCloning,
    LLMClientCaching,
):
    """
    An LLM application: a language model with a system role, tools, guardrails and a chat, which a user profile owns.

    It is the resource that a manifest of kind ``LLMClient`` declares. Before it is deployed, it answers only at the
    platform's own host, e.g. in the web console's workbench. A deployed LLMClient also answers at a host of its own, in
    the platform's API domain or in the account's custom domain.

    The LLMClient's tools, guardrails, agents and API keys are rows of the link models of
    :mod:`smarter.apps.frontoffice.llmclient.models`, e.g.
    :class:`~smarter.apps.frontoffice.llmclient.models.LLMClientPlugin`. Its name is unique among the LLMClients of its
    owner.

    .. code-block:: python

        llmclient = LLMClient.objects.get(user_profile=user_profile, name="example")
        if llmclient.ready:
            print(llmclient.url_llmclient)
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "LLMClients"
        constraints = [
            models.UniqueConstraint(fields=["user_profile", "name"], name="llmclient_llmclient_unique"),
        ]

    def __str__(self) -> str:
        """
        Return the LLMClient's name and primary key, e.g. ``example (42)``.

        It doesn't include :attr:`url`, which requires a lookup of the account's administrator: log records format
        LLMClients often, e.g. several times per request of Smarter Chat's configuration API.

        :returns: The text, or ``undefined`` if the LLMClient has no name.
        """
        return f"{self.name} ({self.pk})" if self.name else "undefined"

    @property
    def is_billable_resource(self) -> bool:
        """
        Whether the use of the resource incurs charges, which is always the case for an LLMClient.

        :returns: True.
        """
        return True


__all__ = ["LLMClient", "validate_provider"]
