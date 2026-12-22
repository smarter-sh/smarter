"""
LLMClient model.

:class:`LLMClient` combines the abstract models of this package, each of which holds one part of an LLMClient, its
database fields included:

    - ``provider``: the LLM that answers its prompts, and their default settings.
    - ``chat_app``: what its chat displays, and which web pages may embed it.
    - ``access``: who may see it, who may chat with it, and how it recognizes them.
    - ``hosts`` and ``urls``: where it answers, and its pages and apis on the platform.
    - ``deployment``: its DNS record and TLS certificate, and the signals that start each step.
    - ``cloning``: copying it, with the resources that it uses.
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
    Implements the LLMClient API model for a customer account.

    This Django model represents an llmclient instance associated with a specific customer account.
    It provides configuration, deployment status, domain management, and API endpoint properties
    for each llmclient. The model supports multiple modes of operation (sandbox, custom, default),
    DNS verification, TLS certificate management, and integration with external providers.

    **Key Features**

    - Associates each llmclient with a customer :class:`Account`.
    - Supports custom domains and DNS verification via :class:`CustomDomain`.
    - Tracks deployment status, TLS certificate issuance, and DNS verification.
    - Configures default provider, model, system role, temperature, and max tokens.
    - Provides properties for generating RFC 1034-compliant names, hosts, and URLs.
    - Supports sandbox, default, and custom domain modes.
    - Integrates with Django signals for deployment and verification events.
    - Serializes llmclient configuration for API and frontend consumption.

    **Usage Example**

    .. code-block:: python

        llmclient = LLMClient.objects.get(account=my_account, name="example")
        if llmclient.ready():
            print(llmclient.url_llmclient)

    **Signals**

    - Emits signals on deployment, DNS verification, and certificate status changes.

    **See Also**

    - :class:`CustomDomain`
    - :class:`CustomDomainDNS`
    - :class:`LLMClientPlugin`
    - :class:`LLMClientAPIKey`
    - :class:`LLMClientExtensions`
    - :class:`LLMClientRequests`

    :raises SmarterValueError: If invalid URLs or domains are provided.
    :raises ValidationError: If provider is not valid.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "LLMClients"
        constraints = [
            models.UniqueConstraint(fields=["user_profile", "name"], name="llmclient_llmclient_unique"),
        ]

    def __str__(self) -> str:
        """
        The LLMClient's name and id.

        Not its :attr:`url`, which reads the account's admin user from the cache: log records format
        LLMClients often, e.g. several times per request of Smarter Chat's configuration api.
        """
        return f"{self.name} ({self.pk})" if self.name else "undefined"

    @property
    def is_billable_resource(self) -> bool:
        """
        Indicates whether the model instance is considered a billable resource.

        This property can be overridden in subclasses to specify which models are billable.
        By default, it returns False, indicating that the base TimestampedModel is not billable.

        :returns: True if the instance is billable, False otherwise.
        :rtype: bool
        """
        return True


__all__ = ["LLMClient", "validate_provider"]
