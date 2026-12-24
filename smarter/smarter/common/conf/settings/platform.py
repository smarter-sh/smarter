# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""The settings that identify a Smarter platform: its environment, root domain and subdomain."""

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
    """The platform's identity: its environment, root domain, platform subdomain, and shared resources."""

    subsystem_logging_loki_url: str = Field(
        "",
        description="The base url of the Loki that stores the platform's pod logs, e.g. http://smarter-loki:3100. Empty: there is none.",
        examples=["http://smarter-loki:3100"],
        title="Loki URL",
    )
    """
    The base url of the `Loki <https://grafana.com/oss/loki/>`__ that stores the last six months of the platform's pod logs.

    The Helm chart runs Loki in the platform's namespace, and sets this to its Service, e.g.
    ``http://smarter-loki:3100``. The MCPServer's staff-only log tools query it, through
    :data:`smarter.apps.core.infrastructure.services.infrastructure` ``.logs``. While it is empty, e.g. in
    local development, the log tools say that there is no log store.
    :type: str
    :default: ``""``
    :raises SmarterConfigurationError: If the value is not an http or https url.
    """

    overrides_file: str = Field(
        "/home/smarter_user/overrides/settings.yaml",
        description="The path of the YAML file of overrides, which overwrite Smarter's Django settings.",
        examples=["/home/smarter_user/overrides/settings.yaml"],
        title="Overrides File",
    )
    """
    The path of the overrides file: a YAML mapping of Django setting names to values, which.

    overwrite every value in ``smarter.settings``.

    :mod:`smarter.settings.utils.overrides` reads the file, from this same environment variable, before
    ``smarter_settings`` is used for anything else. A missing file is not an error: there are no
    overrides from a file. Locally, Docker Compose mounts ``overrides/`` from the repository's root
    here. The Helm chart mounts no file: on Kubernetes, the deployment's overrides are
    ``DJANGO_*`` variables in the chart's ``env``.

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
    The folder from which ``manage.py initialize_bootstrap_secrets`` creates Smarter Secrets, one per file.

    Each file is named after its Secret, e.g. ``openai_api_key``, and holds its value (issue #1099).

    This is how a built-in Provider's, a search service's or a managed vector database's key reaches the platform,
    rather than as an environment variable: the key's only source is then its Smarter Secret, which every service
    reads. The Helm chart mounts the Kubernetes Secret ``smarter-bootstrap-secrets`` here, in the init Job only.
    Locally, docker-compose mounts the repository's ``bootstrap-secrets/`` here, in ``smarter-api`` only, which
    ``make bootstrap-secrets`` fills from ``.env``. A missing folder is not an error: there is nothing to create.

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
    The kind of pod this process runs in: one of :attr:`smarter.common.const.SmarterKubernetesPodKinds.all`, e.g. ``api`` or ``worker-extensions``.

    The Helm chart sets ``SERVICE_TYPE`` on every pod, and docker-compose on every service. It isn't a secret.
    ``smarter_settings`` names the kind when it reports that it is READY, with the checks that it made for
    that kind, and refuses to start a pod whose kind contradicts what it can see for itself, e.g. a
    ``worker-extensions`` pod with a database (:meth:`~smarter.common.conf.settings.Settings.check_service_type`).
    Unset, e.g. in a local script or a ``manage.py`` shell, the kind is unknown, and is reported so.

    :type: Optional[str]
    :default: None, an unknown kind.
    :raises SmarterConfigurationError: If the value is not one of :attr:`smarter.common.const.SmarterKubernetesPodKinds.all`.
    """

    @before_field_validator("service_type")
    def validate_service_type(cls, v: Optional[str]) -> Optional[str]:
        """
        Validate ``service_type``: one of :attr:`smarter.common.const.SmarterKubernetesPodKinds.all`, trimmed and in lower case, or None.

        :param v: The kind, or empty.
        :returns: The kind, or None.
        :raises SmarterConfigurationError: If the value is not one of :attr:`smarter.common.const.SmarterKubernetesPodKinds.all`.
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
        """Validates the 'loki_url' field: an http or https url without a trailing slash, or empty.

        Args:
            v (Optional[str]): the url.

        Returns:
            str: The validated url.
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
    The deployment environment for the platform.

    This setting indicates the environment in which the platform is running,
    such as development, staging, or production. It can be used to adjust
    behavior and configurations based on the environment.

    :type: str
    :default: ``SmarterEnvironments.LOCAL``
    :raises SmarterConfigurationError: If the value is not a valid environment name from SmarterEnvironments.all
    """

    @before_field_validator("environment")
    def validate_environment(cls, v: Optional[str]) -> str:
        """Validates the `environment` field.

        Args:
            v (Optional[str]): The environment value to validate.

        Returns:
            Optional[str]: The validated environment.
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
    The AWS region in front of :attr:`platform_subdomain` in the platform's domain.

    A multi-tenant installation runs in several AWS regions, one per region, after the AWS
    console's own convention: ``ca-central-1.console.smarter.sh``,
    ``us-east-2.console.smarter.sh``. Each of them sets ``platform_subdomain`` to ``console`` and
    this setting to its region. The region is part of every host name the platform derives from
    its domain (the web console, the api, the CDN, deployed LLMClients, the email sender), but not
    of the Kubernetes namespace, which stays ``smarter-console-prod``. Set it with
    ``SMARTER_PLATFORM_REGION_SUBDOMAIN``.

    :type: Optional[str]
    :default: ``None``: the platform is at ``<platform_subdomain>.<platform_root_domain>``
    :raises SmarterConfigurationError: If the value is not a DNS label, e.g. ``us-east-2``.
    """

    @before_field_validator("platform_region_subdomain")
    def validate_platform_region_subdomain(cls, v: Optional[str]) -> Optional[str]:
        """
        Validate the region subdomain: empty, or one DNS label.

        :param v: The value to validate.
        :returns: The region subdomain, or ``None`` when it is empty.
        :raises SmarterConfigurationError: If the value is not a lowercase DNS label.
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
    How many months the SAM journal keeps an entry, and the token charges of its request.

    Celery Beat runs :func:`smarter.apps.core.journal.tasks.retention.prune_journal_entries` every day. It deletes the
    journal entries that are older than this, and the :class:`~smarter.apps.core.account.models.Charge` rows of their
    requests, which the usage reports of Providers and Proxies join to the journal. A charge without a journal entry,
    e.g. while the journal is off, is aggregated and deleted every hour, as it always was. Read from
    ``SMARTER_PLATFORM_JOURNAL_RETENTION_MONTHS``.

    :type: int
    :default: ``12``
    :raises SmarterConfigurationError: If the value is not a positive integer.
    """

    @before_field_validator("platform_journal_retention_months")
    def parse_platform_journal_retention_months(cls, v: Optional[Union[int, str]]) -> int:
        """
        Validate ``platform_journal_retention_months``.

        :param v: The number of months, or a string of it. Empty means the default.
        :returns: The number of months.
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
    The root domain for the platform.

    This setting specifies the primary domain name used by the platform.
    It is used for constructing URLs, email addresses, and other domain-related
    configurations.

    :type: str
    :default: ``"example.com"``
    :raises SmarterConfigurationError: If the value is not a valid domain name.
    """

    @before_field_validator("platform_root_domain")
    def validate_platform_root_domain(cls, v: Optional[str]) -> str:
        """
        Validates the `root_domain` field.

        If the value is not set, returns the default root domain.

        Args:
            v (Optional[str]): The root domain value to validate.

        Returns:
            str: The validated root domain.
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
    If True, enables verbose output of Smarter run-time settings during Django startup.

    This will generate a multi-line header in new terminal windows launched from
    Kubernetes pods running Smarter services.

    :type: bool
    :default: ``False``
    :raises SmarterConfigurationError: If the value is not a boolean.
    """

    @before_field_validator("platform_settings_output")
    def validate_platform_settings_output(cls, v: Optional[Union[bool, str]]) -> bool:
        """Validates the `settings_output` field.

        Args:
            v (Optional[bool]): The settings output value to validate.

        Returns:
            bool: The validated settings output.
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
    A single, lowercase word used as a unique identifier for all shared resources across the Smarter platform.

    This value is used as a prefix or namespace when naming resources that are shared between services,
    environments, or deployments—such as S3 buckets, Kubernetes namespaces, or other cloud resources.
    It ensures that resource names are consistent, easily identifiable, and do not conflict with those
    from other projects or organizations.

    .. important::

        - The identifier should be a simple word, using only lowercase letters.
        - Avoid changing this value after initial deployment, as it would likely lead to resource naming conflicts and unintended consequences in Kubernetes, cloud infrastructure, and other services relying on consistent naming conventions.

    **Typical usage:**
        - As a prefix for cloud resource names (e.g., ``smarter-platform-alpha``)
        - To distinguish resources in multi-tenant or multi-environment deployments
        - For automated naming conventions in infrastructure-as-code and deployment scripts

    **Examples:**
        - ``smarter``
        - ``mycompany``
        - ``myproject``

    :type: str
    :default: ``"smarter"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("platform_shared_resource_identifier")
    def validate_platform_shared_resource_identifier(cls, v: Optional[str]) -> str:
        """Validates the `shared_resource_identifier` field.

        Uses the field's default if no value is received.

        Args:
            v (Optional[str]): The shared resource identifier to validate.

        Returns:
            str: The validated shared resource identifier.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_shared_resource_identifier")

        if not isinstance(v, str):
            raise SmarterConfigurationError(f"shared_resource_identifier of type {type(v)} is not a str: {v}")

        return v

    @cached_property
    def protocol(self) -> str:
        """
        Return the protocol: http or https.

        Example:
            >>> print(smarter_settings.protocol)
            'https'

        See Also:
            - smarter_settings.environment
            - SmarterEnvironments()
        """
        if self.environment in SmarterEnvironments.aws_environments:
            return "https"
        return "http"

    @property
    def environment_is_local(self) -> bool:
        """
        Return True if the environment is local.

        Example:
            >>> print(smarter_settings.environment_is_local)
            True

        See Also:
            - smarter_settings.environment
            - SmarterEnvironments()
        """
        return self.environment == SmarterEnvironments.LOCAL


__all__ = ["PlatformSettings"]
