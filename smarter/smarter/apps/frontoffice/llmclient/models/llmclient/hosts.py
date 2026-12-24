"""The hosts at which an LLMClient answers."""

from typing import Optional

from django.db import models

from smarter.apps.core.account.caching import get_cached_admin_user_for_account
from smarter.apps.core.account.models import MetaDataWithOwnershipModel, UserProfile
from smarter.apps.core.customdomain.models import CustomDomain, CustomDomainDNS
from smarter.common.conf import smarter_settings
from smarter.common.utils import rfc1034_compliant_str
from smarter.lib.django.validators import SmarterValidator


class LLMClientHosts(MetaDataWithOwnershipModel):
    """The LLMClient's default, custom and sandbox hosts, and whether it is deployed, which decides between them."""

    # pylint: disable=C0115
    class Meta:
        abstract = True

    #: The subdomain DNS record associated with this LLMClient.
    #: Example: CustomDomainDNS(id=1, domain="my-llmclient.example.com")
    subdomain = models.OneToOneField(CustomDomainDNS, on_delete=models.CASCADE, blank=True, null=True)

    #: The custom domain associated with this LLMClient.
    #: Example: CustomDomain(id=1, domain="example.com")
    custom_domain = models.OneToOneField(CustomDomain, on_delete=models.CASCADE, blank=True, null=True)

    #: Indicates whether the LLMClient is deployed and accessible via its custom or default domain.
    #: Modifying this value triggers asynchronous deployment or undeployment processes.
    #: Example: True
    deployed = models.BooleanField(default=False, blank=True, null=True)

    @property
    def rfc1034_compliant_name(self) -> str:
        """
        Returns a RFC 1034 compliant name for the LLMClient.

        This name is used
        in the hostname of the LLMClient's default and custom URLs. The name
        is constructed by combining the LLMClient's name and the username of
        the associated user profile, separated by a dot. The resulting name
        adheres to the following rules:

        - lower case
        - alphanumeric characters and hyphens only [a-z0-9-]
        - starts and ends with an alphanumeric character
        - max length of 63 characters
        - no consecutive hyphens
        - no leading or trailing hyphens
        - no underscores or special characters
        - no spaces
        - no dots except for separating the LLMClient name and username
        - no more than one dot

        Examples:

        - For a LLMClient with name "example" and associated user profile "adminuser",
            that IS the account admin, the resulting RFC 1034 compliant name
            would be "example"

        - For a LLMClient with name "example" and associated user profile "user123",
            that is NOT the account admin, the resulting RFC 1034 compliant name
            would be "example.user123"

        :returns: RFC 1034 compliant name
        :rtype: str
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
        The base API domain for the LLMClient.

        This is the domain that is used in the default hostname for the LLMClient.

        Examples:

            example 1. given:

            - environment is "alpha"
            - environment API domain "alpha.api.example.com"

            the resulting base API domain would be: 'alpha.api.example.com'

            example 2. given:

            - environment is "local"
            - environment API domain "api.localhost:9357"

            the resulting base API domain would be: 'api.local.example.com'
        """
        return smarter_settings.environment_api_dns_domain

    @property
    def base_default_host(self) -> str:
        """
        The base default hostname for the LLMClient.

        This is the part of the hostname
        that comes after the RFC 1034 compliant name. It includes the account number
        and the environment API domain.

        Examples:

            example 1. given:

            - a LLMClient associated with an account number "1234-5678-9012"
            - environment is "alpha"
            - environment API domain "alpha.api.example.com"

            the resulting base default host would be: '.1234-5678-9012.alpha.api.example.com'

            example 2. given:

            - a LLMClient associated with an account number "1234-5678-9012"
            - environment is "local"
            - environment API domain "api.localhost:9357"

            the resulting base default host would be: '.1234-5678-9012.api.local.example.com'
        """
        user_profile: UserProfile = self.user_profile
        return f"{user_profile.account.account_number}.{self.base_api_domain}"

    @property
    def default_host(self) -> str:
        """
        The default hostname for the LLMClient.

        Examples:

        example 1. given:

        - self.name: 'example'
        - self.account.account_number: '1234-5678-9012'
        - smarter_settings.environment = "alpha"
        - smarter_settings.environment_api_domain: 'alpha.api.example.com'

        The domain would be: 'example.1234-5678-9012.alpha.api.example.com'

        example 2. given:

        - self.name: 'example'
        - self.account.account_number: '1234-5678-9012'
        - smarter_settings.environment = "local"
        - smarter_settings.environment_api_domain: 'api.localhost:9357'

        The domain would be: 'example.1234-5678-9012.api.local.example.com'

        :returns: default hostname
        :rtype: str
        """
        domain = f"{self.rfc1034_compliant_name}.{self.base_default_host}"
        SmarterValidator.validate_domain(domain)
        return domain

    @property
    def default_url_host(self) -> str:
        """
        The host at which the platform serves the deployed LLMClient, the host of :attr:`default_url`.

        In an AWS environment, it is :attr:`default_host`. In local Docker, :attr:`default_host` is in
        the developers' shared DNS zone, e.g. ``api.local.example.com``, which doesn't resolve to the
        computer that runs the platform, while the platform's own api domain is a localhost domain,
        which every browser resolves to that computer, and which the platform answers.

        Examples:

        - an AWS environment: 'example.1234-5678-9012.alpha.api.example.com'
        - local Docker: 'example.1234-5678-9012.api.localhost:9357'

        :returns: The host of the LLMClient's default url.
        :rtype: str
        """
        user_profile: UserProfile = self.user_profile
        account_number = user_profile.account.account_number
        host = f"{self.rfc1034_compliant_name}.{account_number}.{smarter_settings.environment_api_domain}"
        return host

    @property
    def custom_host(self) -> Optional[str]:
        """
        The custom hostname for the LLMClient.

        Examples:

        - self.name: 'example'
        - self.custom_domain.domain_name: 'example.com'

        example 'example.example.com'

        :returns: custom hostname
        :rtype: Optional[str]
        """
        if self.custom_domain and self.custom_domain.is_verified:
            domain = f"{self.rfc1034_compliant_name}.{self.custom_domain.domain_name}"
            SmarterValidator.validate_domain(domain)
            return domain
        return None

    @property
    def sandbox_host(self) -> str:
        """
        The sandbox hostname for the LLMClient.

        This is the hostname that is
        used when the LLMClient is in sandbox mode. For example, when the
        LLMClient is being used in the Smarter Workbench.

        example 'alpha.platform.smarter.sh'

        :returns: sandbox hostname
        :rtype: str
        """
        return smarter_settings.environment_platform_domain

    @property
    def hostname(self) -> str:
        """
        The hostname for the LLMClient depending on its deployment status.

        Returns either the custom hostname (if deployed), the default hostname, or the sandbox hostname.

        :returns: hostname
        :rtype: str
        """
        if self.deployed:
            return self.custom_host or self.default_host
        return self.sandbox_host


__all__ = ["LLMClientHosts"]
