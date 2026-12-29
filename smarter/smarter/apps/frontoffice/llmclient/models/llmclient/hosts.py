"""The part of the LLMClient model that determines the hosts at which it answers."""

from typing import Optional

from django.db import models

from smarter.apps.core.account.caching import get_cached_admin_user_for_account
from smarter.apps.core.account.models import MetaDataWithOwnershipModel, UserProfile
from smarter.apps.core.customdomain.models import CustomDomain, CustomDomainDNS
from smarter.common.conf import smarter_settings
from smarter.common.utils import rfc1034_compliant_str
from smarter.lib.django.validators import SmarterValidator


class LLMClientHosts(MetaDataWithOwnershipModel):
    """The LLMClient's default, custom and sandbox hosts, and the deployment flag that selects one of them."""

    # pylint: disable=C0115
    class Meta:
        abstract = True

    #: The subdomain DNS record associated with this LLMClient.
    #: Example: CustomDomainDNS(id=1, domain="my-llmclient.example.com")
    subdomain = models.OneToOneField(CustomDomainDNS, on_delete=models.CASCADE, blank=True, null=True)

    #: The custom domain in which the LLMClient answers instead of its default host, once the domain is verified.
    #: Example: CustomDomain(id=1, domain="example.com")
    custom_domain = models.OneToOneField(CustomDomain, on_delete=models.CASCADE, blank=True, null=True)

    #: Whether the LLMClient is deployed, and answers at its custom or default host. Saving a change of this field
    #: starts the deployment or its removal, by Celery tasks: see :meth:`LLMClientDeployment.save`.
    #: Example: True
    deployed = models.BooleanField(default=False, blank=True, null=True)

    @property
    def rfc1034_compliant_name(self) -> str:
        """
        The LLMClient's name as a DNS label, the first label of its default and custom hosts.

        If the owner isn't the account's administrator, their username is appended after a hyphen, because two users of
        an account can have LLMClients of the same name. :func:`~smarter.common.utils.rfc1034_compliant_str` converts
        the result to a label: lower case letters, digits and hyphens, with at most 63 characters.

        Examples, for an LLMClient named ``example``:

        - ``example``, if the account's administrator owns it.
        - ``example-user123``, if the user ``user123`` owns it.

        :returns: The label.
        :raises SmarterValueError: If the name has no characters that are valid in a label.
        """
        user_profile: UserProfile = self.user_profile
        admin_user = get_cached_admin_user_for_account(account=user_profile.cached_account)  # type: ignore[arg-type]
        if user_profile.cached_user == admin_user:
            raw_str = self.name
        else:
            # note: rfc1034_compliant_str() filters out the "."
            raw_str = f"{self.name}-{user_profile.user.username}"
        return rfc1034_compliant_str(raw_str)

    @property
    def base_api_domain(self) -> str:
        """
        The platform's API domain as it exists in DNS, of which :attr:`default_host` is a subdomain.

        Examples:

        - in the alpha environment: ``alpha.api.example.com``
        - in local Docker: ``api.local.example.com``, not ``api.localhost:9357``

        :returns: The domain.
        """
        return smarter_settings.environment_api_dns_domain

    @property
    def base_default_host(self) -> str:
        """
        The part of :attr:`default_host` after the LLMClient's name: the account number and the API domain.

        Examples, for the account ``1234-5678-9012``:

        - in the alpha environment: ``1234-5678-9012.alpha.api.example.com``
        - in local Docker: ``1234-5678-9012.api.local.example.com``

        :returns: The host.
        """
        user_profile: UserProfile = self.user_profile
        return f"{user_profile.account.account_number}.{self.base_api_domain}"

    @property
    def default_host(self) -> str:
        """
        The LLMClient's host in the platform's API domain, as it exists in DNS.

        DNS records, ingresses and certificates use it. Examples, for the LLMClient ``example`` of the account
        ``1234-5678-9012``:

        - in the alpha environment: ``example.1234-5678-9012.alpha.api.example.com``
        - in local Docker: ``example.1234-5678-9012.api.local.example.com``

        :returns: The host.
        :raises SmarterValueError: If the host isn't a valid domain.
        """
        domain = f"{self.rfc1034_compliant_name}.{self.base_default_host}"
        SmarterValidator.validate_domain(domain)
        return domain

    @property
    def default_url_host(self) -> str:
        """
        The host of :attr:`default_url`, at which the platform serves the deployed LLMClient.

        In an AWS environment, it is the same as :attr:`default_host`. In local Docker, :attr:`default_host` belongs to
        the developers' shared DNS zone, and doesn't resolve to the computer that runs the platform. This host is a
        subdomain of ``localhost`` instead, which every browser resolves to that computer.

        Examples:

        - in the alpha environment: ``example.1234-5678-9012.alpha.api.example.com``
        - in local Docker: ``example.1234-5678-9012.api.localhost:9357``

        :returns: The host, with its port if it has one.
        """
        user_profile: UserProfile = self.user_profile
        account_number = user_profile.account.account_number
        host = f"{self.rfc1034_compliant_name}.{account_number}.{smarter_settings.environment_api_domain}"
        return host

    @property
    def custom_host(self) -> Optional[str]:
        """
        The LLMClient's host in its custom domain, e.g. ``example.example.com`` for the domain ``example.com``.

        :returns: The host, or None if the LLMClient has no custom domain, or the domain isn't verified.
        :raises SmarterValueError: If the host isn't a valid domain.
        """
        if self.custom_domain and self.custom_domain.is_verified:
            domain = f"{self.rfc1034_compliant_name}.{self.custom_domain.domain_name}"
            SmarterValidator.validate_domain(domain)
            return domain
        return None

    @property
    def sandbox_host(self) -> str:
        """
        The platform's own host, at which an LLMClient that isn't deployed answers, e.g. ``alpha.platform.example.com``.

        The web console's workbench uses it.

        :returns: The host, with its port if it has one.
        """
        return smarter_settings.environment_platform_domain

    @property
    def hostname(self) -> str:
        """
        The host at which the LLMClient currently answers.

        :returns: If the LLMClient is deployed, :attr:`custom_host`, or :attr:`default_host` if it has none. Otherwise,
            :attr:`sandbox_host`.
        """
        if self.deployed:
            return self.custom_host or self.default_host
        return self.sandbox_host


__all__ = ["LLMClientHosts"]
