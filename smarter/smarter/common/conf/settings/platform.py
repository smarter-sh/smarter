# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""The settings that identify a platform: its environment, domain and kind of pod."""

import re
from functools import cached_property
from typing import Optional, Union

from pydantic import BaseModel, Field

from smarter.common.conf.const import THE_EMPTY_SET
from smarter.common.conf.util import (
    before_field_validator,
    field_default,
    parse_int_setting,
)
from smarter.common.const import SmarterEnvironments, SmarterKubernetesPodKinds
from smarter.common.exceptions import SmarterConfigurationError

# One DNS label: lowercase letters, digits and hyphens, neither first nor last a hyphen.
DNS_LABEL_PATTERN = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")


class PlatformSettings(BaseModel):
    """The environment and domain of the platform, the kind of pod, and the resources that all apps share."""

    subsystem_logging_loki_url: str = Field(
        "",
        description="The base url of the Loki that stores the platform's pod logs, e.g. http://smarter-loki:3100. Empty: there is none.",
        examples=["http://smarter-loki:3100"],
        title="Loki URL",
    )
    """
    The url of the `Loki <https://grafana.com/oss/loki/>`__ server that stores the logs of the platform's pods for six.

    months.

    The Helm chart sets it to the Loki Service in the namespace of the platform. The staff-only log tools of the
    MCPServer query it through :data:`smarter.apps.core.infrastructure.services.infrastructure` ``.logs``. If it is
    empty, as in local development, these tools report that no log store exists.

    Environment variable: ``SMARTER_SUBSYSTEM_LOGGING_LOKI_URL``

    :type: str
    :default: An empty string
    :raises SmarterConfigurationError: If the value is not an http or https url.
    """

    overrides_file: str = Field(
        "/home/smarter_user/overrides/settings.yaml",
        description="The path of the YAML file of overrides, which overwrite Smarter's Django settings.",
        examples=["/home/smarter_user/overrides/settings.yaml"],
        title="Overrides File",
    )
    """
    The path of a YAML file that maps the names of Django settings to values, which override those in.

    ``smarter.settings``.

    :mod:`smarter.settings.utils.overrides` reads the file on startup. The file is optional. In docker-compose, the path
    is that of the repository's ``overrides/`` folder. The Helm chart mounts no file, and specifies overrides as
    ``DJANGO_*`` variables in its ``env``.

    Environment variable: ``SMARTER_OVERRIDES_FILE``

    :type: str
    :default: ``"/home/smarter_user/overrides/settings.yaml"``
    """

    bootstrap_secrets_dir: str = Field(
        "/home/smarter_user/bootstrap-secrets",
        description="The folder of files from which the init Job creates Smarter Secrets, one per file.",
        examples=["/home/smarter_user/bootstrap-secrets"],
        title="Bootstrap Secrets Folder",
    )
    """
    The folder from which ``manage.py initialize_bootstrap_secrets`` creates Smarter Secrets.

    Each file has the name of a Secret, e.g. ``openai_api_key``, and contains its value. The Secrets contain the api
    keys of the built-in Providers, the search services and the managed vector databases. The folder is optional.

    The Helm chart mounts the Kubernetes Secret ``smarter-bootstrap-secrets`` at this path, only in the init Job.
    docker-compose mounts the repository's ``bootstrap-secrets/`` folder, only in ``smarter-api``.
    ``make bootstrap-secrets`` creates its files from ``.env``.

    Environment variable: ``SMARTER_BOOTSTRAP_SECRETS_DIR``

    :type: str
    :default: ``"/home/smarter_user/bootstrap-secrets"``
    """

    service_type: Optional[str] = Field(
        None,
        validation_alias="SERVICE_TYPE",
        description="The kind of pod this process runs in, e.g. api or worker-tools. Empty: unknown.",
        examples=["api"],
        title="Service Type",
    )
    """
    The kind of pod in which the process runs, e.g. ``api`` or ``worker-extensions``.

    The Helm chart sets it in every pod, and docker-compose in every service. On startup, the platform verifies that the
    kind is consistent with the environment of the process, e.g. that a ``worker-extensions`` pod has no database. See
    :meth:`~smarter.common.conf.settings.Settings.check_service_type`. In a local script or ``manage.py shell``, it
    isn't set, and the kind is unknown.

    Environment variable: ``SERVICE_TYPE``

    :type: Optional[str]
    :default: None
    :raises SmarterConfigurationError: If the value is not one of
        :attr:`SmarterKubernetesPodKinds.all <smarter.common.const.SmarterKubernetesPodKinds.all>`.
    """

    @before_field_validator("service_type")
    def validate_service_type(cls, v: Optional[str]) -> Optional[str]:
        """
        Validate :attr:`service_type`.

        :param v: The value.
        :returns: The kind in lower case, or None if the value is empty.
        :raises SmarterConfigurationError: If the value is not one of
            :attr:`SmarterKubernetesPodKinds.all <smarter.common.const.SmarterKubernetesPodKinds.all>`.
        """
        if v in THE_EMPTY_SET:
            return None
        kind = str(v).strip().lower()
        if not kind:
            return None
        if kind not in SmarterKubernetesPodKinds.all:
            known = ", ".join(SmarterKubernetesPodKinds.all)
            raise SmarterConfigurationError(f"SERVICE_TYPE {kind!r} is not one of: {known}.")
        return kind

    @before_field_validator("subsystem_logging_loki_url")
    def validate_subsystem_logging_loki_url(cls, v: Optional[str]) -> str:
        """
        Validate :attr:`subsystem_logging_loki_url`.

        :param v: The value.
        :returns: The url without a trailing slash, or an empty string.
        :raises SmarterConfigurationError: If the value is not an http or https url.
        """
        if v is None or str(v).strip() == "":
            return ""
        v = str(v).strip().rstrip("/")
        if not v.startswith(("http://", "https://")):
            raise SmarterConfigurationError(f"loki_url {v} must be an http or https url.")
        return v

    environment: str = Field(
        SmarterEnvironments.LOCAL,
        description="The deployment environment for the platform.",
        examples=SmarterEnvironments.all,
        title="Deployment Environment",
    )
    """
    The environment in which the platform runs, one of.

    :attr:`SmarterEnvironments.all <smarter.common.const.SmarterEnvironments.all>`.

    The domains, urls, bucket names and Kubernetes namespace of the platform depend on it.

    Environment variable: ``SMARTER_ENVIRONMENT``

    :type: str
    :default: ``SmarterEnvironments.LOCAL``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("environment")
    def validate_environment(cls, v: Optional[str]) -> str:
        """
        Validate :attr:`environment`.

        :param v: The value.
        :returns: The environment, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "environment")
        if not isinstance(v, str):
            raise SmarterConfigurationError(f"environment of type {type(v)} is not a str: {v}")
        return v

    platform_subdomain: Optional[str] = Field(
        "platform",
        description="The subdomain for the platform, used in constructing URLs and email addresses.",
        examples=["platform", "ubc"],
        title="Platform Subdomain",
    )
    """
    The subdomain of the platform, e.g. ``console`` for ``console.example.com``.

    Environment variable: ``SMARTER_PLATFORM_SUBDOMAIN``

    :type: Optional[str]
    :default: ``"platform"``
    """

    platform_region_subdomain: Optional[str] = Field(
        None,
        description=(
            "The AWS region in front of the platform's subdomain, for a regional installation: "
            "ca-central-1 puts the platform at ca-central-1.console.example.com. Empty: none."
        ),
        examples=["ca-central-1", "us-east-2", "eu-central-2"],
        title="Platform Region Subdomain",
    )
    """
    The AWS region that precedes :attr:`platform_subdomain` in the domain of the platform.

    It distinguishes the installations of a platform that runs in several AWS regions, e.g.
    ``ca-central-1.console.example.com`` and ``us-east-2.console.example.com``. It is part of the domains of the web
    console, the api, the CDN, LLMClients and the sender of email, but not of the Kubernetes namespace.

    Environment variable: ``SMARTER_PLATFORM_REGION_SUBDOMAIN``

    :type: Optional[str]
    :default: None, for the domain ``<platform_subdomain>.<platform_root_domain>``
    :raises SmarterConfigurationError: If the value is not a DNS label in lower case.
    """

    @before_field_validator("platform_region_subdomain")
    def validate_platform_region_subdomain(cls, v: Optional[str]) -> Optional[str]:
        """
        Validate :attr:`platform_region_subdomain`.

        :param v: The value.
        :returns: The region, or None if the value is empty.
        :raises SmarterConfigurationError: If the value is not a DNS label in lower case.
        """
        if v in THE_EMPTY_SET:
            return None
        if not isinstance(v, str):
            raise SmarterConfigurationError(f"platform_region_subdomain of type {type(v)} is not a str: {v}")
        is_dns_label = DNS_LABEL_PATTERN.fullmatch(v) is not None
        if not is_dns_label:
            raise SmarterConfigurationError(
                f"platform_region_subdomain is not a lowercase DNS label, such as us-east-2: {v}"
            )
        return v

    platform_journal_retention_months: int = Field(
        12,
        ge=1,
        description="How many months the SAM journal keeps an entry, and the token charges of its request.",
        examples=[12],
        title="Journal Retention Months",
    )
    """
    The number of months to keep the entries of the SAM journal, and the charges of their requests.

    :func:`smarter.apps.core.journal.tasks.retention.prune_journal_entries` runs once a day, and deletes the older
    entries and their :class:`~smarter.apps.core.account.models.Charge` rows. The usage reports of Providers and Proxies
    depend on both. Charges without a journal entry are aggregated and deleted every hour.

    Environment variable: ``SMARTER_PLATFORM_JOURNAL_RETENTION_MONTHS``

    :type: int
    :default: 12
    :raises SmarterConfigurationError: If the value is not a positive integer.
    """

    @before_field_validator("platform_journal_retention_months")
    def parse_platform_journal_retention_months(cls, v: Optional[Union[int, str]]) -> int:
        """
        Validate :attr:`platform_journal_retention_months`.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a positive integer.
        """
        return parse_int_setting(
            "platform_journal_retention_months",
            v,
            field_default(cls, "platform_journal_retention_months"),
            minimum=1,
        )

    platform_root_domain: str = Field(
        "example.com",
        description="The root domain for the platform.",
        examples=["example.com"],
        title="Root Domain",
    )
    """
    The root domain of the platform, from which its domains, urls and email addresses are derived.

    Environment variable: ``SMARTER_PLATFORM_ROOT_DOMAIN``

    :type: str
    :default: ``"example.com"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("platform_root_domain")
    def validate_platform_root_domain(cls, v: Optional[str]) -> str:
        """
        Validate :attr:`platform_root_domain`.

        :param v: The value.
        :returns: The domain, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_root_domain")

        if not isinstance(v, str):
            raise SmarterConfigurationError(f"root_domain of type {type(v)} is not a str: {v}")

        return v

    platform_settings_output: bool = Field(
        False,
        description="Flag to enable or disable output of settings for debugging purposes.",
        examples=[True, False],
        title="Settings Output",
    )
    """
    Whether to output the settings when Django starts, for debugging.

    The output also appears in a new terminal in a pod.

    Environment variable: ``SMARTER_PLATFORM_SETTINGS_OUTPUT``

    :type: bool
    :default: False
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    @before_field_validator("platform_settings_output")
    def validate_platform_settings_output(cls, v: Optional[Union[bool, str]]) -> bool:
        """
        Validate :attr:`platform_settings_output`.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_settings_output")
        if isinstance(v, bool):
            return v
        if isinstance(v, str):
            return v.lower() in ["true", "1", "t", "y", "yes"]
        raise SmarterConfigurationError(f"settings_output of type {type(v)} is not a bool: {v}")

    platform_shared_resource_identifier: str = Field(
        "smarter",
        description="Smarter 1-word identifier to be used when naming any shared resource.",
        examples=["smarter", "mycompany", "myproject"],
        title="Shared Resource Identifier",
    )
    """
    The prefix of the names of the resources that the platform creates, e.g. in Kubernetes and AWS.

    It must be a single word in lower case, e.g. ``mycompany``.

    .. important::
        Don't change the value after the first deployment, because the names of the existing resources contain it.

    Environment variable: ``SMARTER_PLATFORM_SHARED_RESOURCE_IDENTIFIER``

    :type: str
    :default: ``"smarter"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("platform_shared_resource_identifier")
    def validate_platform_shared_resource_identifier(cls, v: Optional[str]) -> str:
        """
        Validate :attr:`platform_shared_resource_identifier`.

        :param v: The value.
        :returns: The identifier, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_shared_resource_identifier")

        if not isinstance(v, str):
            raise SmarterConfigurationError(f"shared_resource_identifier of type {type(v)} is not a str: {v}")

        return v

    @cached_property
    def protocol(self) -> str:
        """The protocol of the platform's urls: ``https`` in a deployed environment, or ``http`` in the local one."""
        if self.environment in SmarterEnvironments.aws_environments:
            return "https"
        return "http"

    @property
    def environment_is_local(self) -> bool:
        """Whether the platform runs in the local environment."""
        return self.environment == SmarterEnvironments.LOCAL


__all__ = ["PlatformSettings"]
