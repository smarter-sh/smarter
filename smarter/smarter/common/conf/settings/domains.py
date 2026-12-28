# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""
Derive the domains, urls and bucket names of the platform from its root domain and environment.

An operator configures only a few values, such as the root domain, and this module constructs all others from them, so
that they are consistent throughout the platform, its cloud resources and its documentation. With the root domain
``example.com`` and the default subdomain ``platform``, they are:

==================  ==================================  ============================
Purpose             ``alpha``                           ``prod``
==================  ==================================  ============================
Web console         ``alpha.platform.example.com``      ``platform.example.com``
Api and LLMClients  ``alpha.api.platform.example.com``  ``api.platform.example.com``
CDN                 ``cdn.alpha.platform.example.com``  ``cdn.platform.example.com``
==================  ==================================  ============================

A property whose name begins with ``environment_`` refers to the current environment, and one that begins with ``root_``
refers to production, regardless of the current environment. In the local environment, the web console is located at
``localhost:9357``. ``localhost`` can't have DNS records, so ``local.example.com`` represents the local environment
where a real domain is required.

Always use these properties, and never construct a domain in other code.
"""

from functools import cached_property
from typing import List, Optional, Union
from urllib.parse import urlparse

from pydantic import Field, model_validator

from smarter.common.conf.const import THE_EMPTY_SET
from smarter.common.conf.util import (
    before_field_validator,
    comma_separated,
    field_default,
    input_value,
)
from smarter.common.const import (
    SMARTER_API_SUBDOMAIN,
    SMARTER_LOCAL_PORT,
    SmarterEnvironments,
)
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib.django.validators import SmarterValidator

from .platform import PlatformSettings


class DomainSettings(PlatformSettings):
    """
    Declare the hosts that the platform serves, and derive its domains, urls and bucket names.

    Only :attr:`allowed_hosts` and :attr:`api_schema` can be configured here. The others are read-only properties, which
    are computed when they are first used:

    .. code-block:: python

        from smarter.common.conf import smarter_settings

        smarter_settings.environment_platform_url  # e.g. "https://platform.example.com/"
        smarter_settings.environment_api_domain    # e.g. "api.platform.example.com"
    """

    allowed_hosts: List[str] = Field(
        ["localhost", "testserver"],
        description="The hosts that the platform serves: its own domains, and those set with SMARTER_ALLOWED_HOSTS.",
        examples=[["localhost", "testserver"]],
        title="Allowed Hosts",
    )
    """
    The hosts that the platform serves, separated by commas, for Django's ``ALLOWED_HOSTS``.

    :meth:`add_platform_hosts` adds the platform's own domains. ``localhost`` is required for Kubernetes probes, and
    ``testserver`` for Django's test client.
    :class:`smarter.apps.frontoffice.llmclient.middleware.security.SmarterSecurityMiddleware` also validates hosts.

    Environment variable: ``SMARTER_ALLOWED_HOSTS``

    :type: List[str]
    :default: ``localhost``, ``testserver`` and the platform's domains
    :raises SmarterConfigurationError: If the value isn't a list.
    """

    api_schema: str = Field(
        "http",
        description="The schema of the api's urls, http or https. Set with SMARTER_API_SCHEMA. Always http locally.",
        examples=["http", "https"],
        title="API Schema",
    )
    """
    The scheme of the api's urls, ``http`` or ``https``.

    In the local environment, it is always ``http``.

    Environment variable: ``SMARTER_API_SCHEMA``

    :type: str
    :default: ``"http"``
    :raises SmarterConfigurationError: If the value is neither ``http`` nor ``https``.
    """

    @before_field_validator("allowed_hosts")
    def validate_allowed_hosts(cls, v: Optional[Union[List[str], str]]) -> List[str]:
        """
        Split :attr:`allowed_hosts` into a list.

        :meth:`add_platform_hosts` validates the hosts afterwards.

        :param v: A list, or a comma-separated string.
        :returns: The hosts, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value isn't a list.
        """
        if v in THE_EMPTY_SET:
            return list(field_default(cls, "allowed_hosts"))
        v = comma_separated(v)
        if not isinstance(v, list):
            raise SmarterConfigurationError(f"allowed_hosts of type {type(v)} is not a list.")
        return [str(host) for host in v]

    @before_field_validator("api_schema")
    def validate_api_schema(cls, v: Optional[str]) -> str:
        """
        Convert :attr:`api_schema` to lower case, and verify that it is ``http`` or ``https``.

        :param v: The value.
        :returns: The scheme in lower case, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is neither ``http`` nor ``https``.
        """
        if v in THE_EMPTY_SET:
            return str(field_default(cls, "api_schema"))
        if not isinstance(v, str) or v.strip().lower() not in ("http", "https"):
            raise SmarterConfigurationError(f"api_schema {v} is neither http nor https.")
        return v.strip().lower()

    @model_validator(mode="before")
    @classmethod
    def local_api_schema(cls, data: object) -> object:
        """
        Set :attr:`api_schema` to ``http`` in the local environment, which doesn't support HTTPS.

        :param data: The input data.
        :returns: The data, including the scheme.
        """
        if not isinstance(data, dict):
            return data
        environment = input_value(cls, data, "environment")
        if environment != SmarterEnvironments.LOCAL:
            return data
        local = dict(data)
        local["api_schema"] = "http"
        return local

    @model_validator(mode="after")
    def add_platform_hosts(self) -> "DomainSettings":
        """
        Add the platform's domains to :attr:`allowed_hosts`.

        A host that has a port is also added without it.

        :returns: The settings.
        :raises SmarterValueError: If a host is invalid.
        """
        hosts = [
            self.environment_platform_domain,
            self.environment_api_domain,
            f".{self.environment_api_domain}",
        ]
        for host in self.allowed_hosts:
            hosts.append(host)
        for host in list(hosts):
            parsed = urlparse(f"//{host}")
            if parsed.hostname and parsed.hostname not in hosts:
                hosts.append(parsed.hostname)
        for host in hosts:
            SmarterValidator.validate_hostname(host)
        unique_hosts = sorted(set(hosts))
        # the settings are frozen: this is the one place that completes a field after validation.
        object.__setattr__(self, "allowed_hosts", unique_hosts)
        return self

    @cached_property
    def environment_cdn_domain(self) -> str:
        """
        The domain of the CDN of this environment.

        Example: ``cdn.alpha.platform.example.com``, or ``cdn.local.example.com`` in the local environment
        """
        if self.environment_is_local:
            # returns cdn.local.example.com
            return f"cdn.{SmarterEnvironments.LOCAL}.{self.platform_root_domain}"
        return f"cdn.{self.environment_platform_domain}"

    @cached_property
    def environment_cdn_url(self) -> str:
        """
        The url of the CDN of this environment.

        The Terraform modules of the CDN are in https://github.com/smarter-sh/smarter-infrastructure.

        Example: ``https://cdn.alpha.platform.example.com/``

        :raises SmarterConfigurationError: If the domain is empty.
        """
        retval = SmarterValidator.urlify(self.environment_cdn_domain, environment=self.environment)
        if retval is None:
            raise SmarterConfigurationError(
                f"Invalid environment_cdn_domain: {self.environment_cdn_domain}. "
                "Please check your environment settings."
            )
        return retval

    @cached_property
    def root_cdn_domain(self) -> str:
        """
        The domain of the CDN of the root domain.

        Example: ``cdn.example.com``
        """
        return f"cdn.{self.platform_root_domain}"

    @cached_property
    def root_cdn_url(self) -> str:
        """
        The url of the CDN of the root domain.

        Example: ``https://cdn.example.com/``

        :raises SmarterConfigurationError: If the domain is empty.
        """
        retval = SmarterValidator.urlify(self.root_cdn_domain, environment=self.environment)
        if retval is None:
            raise SmarterConfigurationError(
                f"Invalid root_cdn_domain: {self.root_cdn_domain}. " "Please check your environment settings."
            )
        return retval

    @cached_property
    def platform_host_subdomain(self) -> str:
        """
        The part of the platform's domains that precedes the root domain.

        It is :attr:`platform_subdomain`, preceded by :attr:`platform_region_subdomain` if it is set. All domains of the
        platform contain it.

        Example: ``platform``, or ``ca-central-1.console``

        :type: str
        """
        if self.platform_region_subdomain:
            return f"{self.platform_region_subdomain}.{self.platform_subdomain}"
        return str(self.platform_subdomain)

    @cached_property
    def root_platform_domain(self) -> str:
        """
        The domain of the web console in the production environment.

        Example: ``platform.example.com``
        """
        return f"{self.platform_host_subdomain}.{self.platform_root_domain}"

    @cached_property
    def root_proxy_domain(self) -> str:
        """
        The domain that represents the local environment in DNS, where ``localhost`` can't be used.

        Example: ``local.example.com``
        """
        return f"{SmarterEnvironments.LOCAL}.{self.platform_root_domain}"

    @cached_property
    def platform_url(self) -> str:
        """
        The url of :attr:`root_platform_domain`.

        Example: ``https://platform.example.com/``

        :raises SmarterConfigurationError: If the domain is empty.
        """
        retval = SmarterValidator.urlify(self.root_platform_domain, environment=self.environment)
        if retval is None:
            raise SmarterConfigurationError(
                f"Invalid root_platform_domain: {self.root_platform_domain}. " "Please check your environment settings."
            )
        return retval

    @cached_property
    def environment_platform_domain(self) -> str:
        """
        The domain of the web console in this environment.

        Example: ``platform.example.com`` in production, ``alpha.platform.example.com`` in alpha, and ``localhost:9357``
        in the local environment
        """
        if self.environment == SmarterEnvironments.PROD:
            return self.root_platform_domain
        if self.environment in SmarterEnvironments.aws_environments:
            return f"{self.environment}.{self.root_platform_domain}"
        if self.environment_is_local:
            return f"localhost:{SMARTER_LOCAL_PORT}"
        # default domain format
        return f"{self.environment}.{self.root_platform_domain}"

    @cached_property
    def environment_platform_url(self) -> str:
        """
        The url of :attr:`environment_platform_domain`.

        Example: ``https://alpha.platform.example.com/``

        :raises SmarterConfigurationError: If the domain is empty.
        """
        retval = SmarterValidator.urlify(self.environment_platform_domain, environment=self.environment)
        if retval is None:
            raise SmarterConfigurationError(
                f"Invalid environment_platform_domain: {self.environment_platform_domain}. "
                "Please check your environment settings."
            )
        return retval

    @cached_property
    def all_domains(self) -> List[str]:
        """
        The domains of the web console and the api in all deployed environments, and the root domain, sorted.

        :type: List[str]
        """
        environments = [
            None,  # for root domains (no environment prefix)
            SmarterEnvironments.ALPHA,
            SmarterEnvironments.BETA,
            SmarterEnvironments.NEXT,
        ]
        subdomains = [
            self.platform_host_subdomain,
            self.api_subdomain,
        ]
        domains = set()
        # Add root domains
        domains.add(self.platform_root_domain)
        domains.add(self.root_api_domain)
        domains.add(self.root_platform_domain)
        # Add environment/subdomain combinations
        for subdomain in subdomains:
            # example: platform.example.com, api.platform.example.com
            domains.add(f"{subdomain}.{self.platform_root_domain}")
            for environment in environments[1:]:  # skip None for env-prefixed
                # example: alpha.platform.example.com, alpha.api.platform.example.com
                domains.add(f"{environment}.{subdomain}.{self.platform_root_domain}")
        return sorted(domains)

    @cached_property
    def environment_url(self) -> str:
        """
        The url of the web console in this environment, which is the same as :attr:`environment_platform_url`.

        Example: ``https://alpha.platform.example.com/``

        :raises SmarterConfigurationError: If the domain is empty.
        """
        retval = SmarterValidator.urlify(self.environment_platform_domain, environment=self.environment)
        if retval is None:
            raise SmarterConfigurationError(
                f"Invalid environment_platform_domain: {self.environment_platform_domain}. "
                "Please check your environment settings."
            )
        return retval

    @cached_property
    def platform_name(self) -> str:
        """
        The first label of the root domain.

        Example: ``smarter`` for ``smarter.sh``
        """
        return self.platform_root_domain.split(".")[0]

    @cached_property
    def function_calling_identifier_prefix(self) -> str:
        """
        The prefix of the function names of Plugins, with which an LLM calls them.

        Example: ``smarter_plugin``
        """
        return f"{self.platform_name}_plugin"

    @cached_property
    def environment_namespace(self) -> str:
        """
        The Kubernetes namespace of this environment.

        Example: ``smarter-platform-alpha``

        :raises SmarterConfigurationError: If the environment is unknown.
        """
        if self.environment_is_local:
            return f"{self.platform_name}-{SmarterEnvironments.LOCAL}"
        if self.environment in SmarterEnvironments.aws_environments:
            return f"{self.platform_name}-{self.platform_subdomain}-{self.environment}"
        raise SmarterConfigurationError(
            f"Invalid environment: {self.environment}. Please check your environment settings."
        )

    @property
    def api_subdomain(self) -> str:
        """The subdomain of the api, :data:`smarter.common.const.SMARTER_API_SUBDOMAIN`."""
        return SMARTER_API_SUBDOMAIN

    @cached_property
    def root_api_domain(self) -> str:
        """
        The domain of the api in the production environment.

        Example: ``api.platform.example.com``
        """
        return f"{self.api_subdomain}.{self.platform_host_subdomain}.{self.platform_root_domain}"

    @cached_property
    def proxy_api_domain(self) -> str:
        """
        The domain of the api that represents the local environment in DNS.

        Example: ``api.local.example.com``
        """
        return f"{self.api_subdomain}.{self.root_proxy_domain}"

    @cached_property
    def environment_api_domain(self) -> str:
        """
        The domain of the api in this environment.

        Example: ``api.platform.example.com`` in production, ``alpha.api.platform.example.com`` in alpha, and
        ``api.localhost:9357`` in the local environment
        """
        if self.environment == SmarterEnvironments.PROD:
            return self.root_api_domain
        if self.environment in SmarterEnvironments.aws_environments:
            return f"{self.environment}.{self.root_api_domain}"
        if self.environment_is_local:
            return f"{self.api_subdomain}.localhost:{SMARTER_LOCAL_PORT}"
        # default domain format
        return f"{self.environment}.{self.root_api_domain}"

    @cached_property
    def environment_api_dns_domain(self) -> str:
        """
        The domain of the api in this environment, as it exists in DNS.

        It is :attr:`environment_api_domain` in a deployed environment, and :attr:`proxy_api_domain` elsewhere. The DNS
        zone of this domain contains the A records of LLMClients, and the cert-manager ClusterIssuer of the same name
        issues their certificates.
        """
        if self.environment in SmarterEnvironments.aws_environments:
            return self.environment_api_domain
        return self.proxy_api_domain

    @cached_property
    def environment_api_url(self) -> str:
        """
        The url of :attr:`environment_api_domain`.

        Example: ``https://alpha.api.platform.example.com/``

        :raises SmarterConfigurationError: If the domain is empty.
        """
        retval = SmarterValidator.urlify(self.environment_api_domain, environment=self.environment)
        if retval is None:
            raise SmarterConfigurationError(
                f"Invalid environment_api_domain: {self.environment_api_domain}. "
                "Please check your environment settings."
            )
        return retval

    @cached_property
    def aws_s3_bucket_name(self) -> str:
        """
        The name of the public S3 bucket of this environment, whose content the CDN serves.

        Example: ``alpha.platform.example.com``, or ``local.example.com`` in the local environment
        """
        if self.environment_is_local:
            return self.root_proxy_domain
        return self.environment_platform_domain

    @cached_property
    def aws_s3_exports_bucket_name(self) -> str:
        """
        The name of the private S3 bucket of this environment, which contains the data exports of users.

        Users download an export with a presigned url. See
        :class:`smarter.apps.core.infrastructure.providers.aws.storage.S3StorageService`.

        Example: ``exports.alpha.platform.example.com``
        """
        return f"exports.{self.aws_s3_bucket_name}"


__all__ = ["DomainSettings"]
