# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""The settings of Celery queues, and of the tasks that deploy LLMClients and custom domains."""

from typing import Literal, Optional, Union

from pydantic import BaseModel, Field

from smarter.common.conf.const import THE_EMPTY_SET
from smarter.common.conf.util import (
    before_field_validator,
    field_default,
    parse_int_setting,
)
from smarter.common.exceptions import SmarterConfigurationError


class TaskSettings(BaseModel):
    """The Celery queues, and the settings of the tasks that deploy LLMClients and custom domains."""

    app_llmclient_tasks_create_dns_record: bool = Field(
        True,
        description="True if DNS records should be created for llmclient tasks.",
        title="LLMClient Tasks Create DNS Record",
    )
    """
    Whether deploying an LLMClient creates an A record for its domain.

    Set it to false if the DNS zone of the api contains a wildcard A record.

    Environment variable: ``SMARTER_APP_LLMCLIENT_TASKS_CREATE_DNS_RECORD``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    @before_field_validator("app_llmclient_tasks_create_dns_record")
    def parse_app_llmclient_tasks_create_dns_record(cls, v: Optional[Union[bool, str]]) -> bool:
        """
        Validate :attr:`app_llmclient_tasks_create_dns_record`.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
        """
        if isinstance(v, bool):
            return v
        if v in THE_EMPTY_SET:
            return field_default(cls, "app_llmclient_tasks_create_dns_record")
        if isinstance(v, str):
            return v.lower() in ["true", "1", "t", "y", "yes"]

        raise SmarterConfigurationError(f"could not validate llmclient_tasks_create_dns_record: {v}")

    app_llmclient_tasks_create_ingress_manifest: bool = Field(
        True,
        description="True if ingress manifests should be created for llmclient tasks.",
        title="LLMClient Tasks Create Ingress Manifest",
    )
    """
    Whether deploying an LLMClient creates a Kubernetes Ingress for its domain.

    Environment variable: ``SMARTER_APP_LLMCLIENT_TASKS_CREATE_INGRESS_MANIFEST``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    @before_field_validator("app_llmclient_tasks_create_ingress_manifest")
    def parse_app_llmclient_tasks_create_ingress_manifest(cls, v: Optional[Union[bool, str]]) -> bool:
        """
        Validate :attr:`app_llmclient_tasks_create_ingress_manifest`.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
        """
        if isinstance(v, bool):
            return v
        if v in THE_EMPTY_SET:
            return field_default(cls, "app_llmclient_tasks_create_ingress_manifest")
        if isinstance(v, str):
            return v.lower() in ["true", "1", "t", "y", "yes"]

        raise SmarterConfigurationError(f"could not validate llmclient_tasks_create_ingress_manifest: {v}")

    app_customdomain_tasks_create_cluster_issuer: bool = Field(
        True,
        description="True if a custom domain's verification creates its cert-manager ClusterIssuer.",
        title="Custom Domain Tasks Create Cluster Issuer",
    )
    """
    Whether verifying a custom domain creates a cert-manager ClusterIssuer.

    The ClusterIssuer issues the TLS certificates of the hosts in the domain. See
    :mod:`smarter.apps.core.customdomain.cluster_issuer`. If False, e.g. because the cluster has no cert-manager, a
    custom domain is verified as soon as its DNS is delegated to Smarter.

    Environment variable: ``SMARTER_APP_CUSTOMDOMAIN_TASKS_CREATE_CLUSTER_ISSUER``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    @before_field_validator("app_customdomain_tasks_create_cluster_issuer")
    def parse_app_customdomain_tasks_create_cluster_issuer(cls, v: Optional[Union[bool, str]]) -> bool:
        """
        Validate :attr:`app_customdomain_tasks_create_cluster_issuer`.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
        """
        if isinstance(v, bool):
            return v
        if v in THE_EMPTY_SET:
            return field_default(cls, "app_customdomain_tasks_create_cluster_issuer")
        if isinstance(v, str):
            return v.lower() in ["true", "1", "t", "y", "yes"]

        raise SmarterConfigurationError(f"could not validate app_customdomain_tasks_create_cluster_issuer: {v}")

    app_llmclient_tasks_default_ttl: int = Field(
        600,
        description="Default TTL (time to live) for DNS records created in AWS Route53 during LLMClient deployment.",
        title="LLMClient Tasks Default TTL",
        ge=0,
    )
    """
    The TTL, in seconds, of the DNS records of LLMClients.

    Environment variable: ``SMARTER_APP_LLMCLIENT_TASKS_DEFAULT_TTL``

    :type: int
    :default: 600
    :raises SmarterConfigurationError: If the value is not a non-negative integer.
    """

    @before_field_validator("app_llmclient_tasks_default_ttl")
    def parse_app_llmclient_tasks_default_ttl(cls, v: Optional[Union[int, str]]) -> int:
        """
        Validate :attr:`app_llmclient_tasks_default_ttl`.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a non-negative integer.
        """
        return parse_int_setting(
            "app_llmclient_tasks_default_ttl", v, field_default(cls, "app_llmclient_tasks_default_ttl"), minimum=0
        )

    app_llmclient_tasks_celery_max_retries: int = Field(
        3,
        gt=0,
        description="Maximum number of retries for llmclient tasks in Celery.",
        title="LLMClient Tasks Celery Max Retries",
    )
    """
    The maximum number of times that a Celery task is retried.

    Environment variable: ``SMARTER_APP_LLMCLIENT_TASKS_CELERY_MAX_RETRIES``

    :type: int
    :default: 3
    :raises SmarterConfigurationError: If the value is not a positive integer.
    """

    @before_field_validator("app_llmclient_tasks_celery_max_retries")
    def parse_app_llmclient_tasks_celery_max_retries(cls, v: Optional[Union[int, str]]) -> int:
        """
        Validate :attr:`app_llmclient_tasks_celery_max_retries`.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a positive integer.
        """
        return parse_int_setting(
            "app_llmclient_tasks_celery_max_retries", v, field_default(cls, "app_llmclient_tasks_celery_max_retries")
        )

    app_llmclient_tasks_celery_retry_backoff: bool = Field(
        True,
        description="If True, enables exponential backoff for Celery task retries related to LLMClient deployment and management",
        title="LLMClient Tasks Celery Retry Backoff",
    )
    """
    Whether the delay between the retries of a Celery task increases exponentially.

    Environment variable: ``SMARTER_APP_LLMCLIENT_TASKS_CELERY_RETRY_BACKOFF``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    @before_field_validator("app_llmclient_tasks_celery_retry_backoff")
    def parse_app_llmclient_tasks_celery_retry_backoff(cls, v: Optional[Union[bool, str]]) -> bool:
        """
        Validate :attr:`app_llmclient_tasks_celery_retry_backoff`.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
        """
        if isinstance(v, bool):
            return v
        if v in THE_EMPTY_SET:
            return field_default(cls, "app_llmclient_tasks_celery_retry_backoff")
        if isinstance(v, str):
            return v.lower() in ["true", "1", "t", "y", "yes"]

        raise SmarterConfigurationError(f"could not validate llmclient_tasks_celery_retry_backoff: {v}")

    app_llmclient_tasks_celery_task_queue: str = Field(
        "default_celery_task_queue",
        description="The Celery task queue name for llmclient tasks.",
        title="LLMClient Tasks Celery Task Queue",
    )
    """
    The Celery queue of the platform's operational tasks, e.g. those of the prompt history, charges and budgets.

    Environment variable: ``SMARTER_APP_LLMCLIENT_TASKS_CELERY_TASK_QUEUE``

    :type: str
    :default: ``"default_celery_task_queue"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("app_llmclient_tasks_celery_task_queue")
    def validate_app_llmclient_tasks_celery_task_queue(cls, v: Optional[str]) -> str:
        """
        Validate :attr:`app_llmclient_tasks_celery_task_queue`.

        :param v: The value.
        :returns: The name of the queue, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "app_llmclient_tasks_celery_task_queue")

        if not isinstance(v, str):
            raise SmarterConfigurationError(f"llmclient_tasks_celery_task_queue of type {type(v)} is not a str: {v}")

        return v

    app_infrastructure_tasks_celery_task_queue: str = Field(
        "infrastructure_celery_task_queue",
        description="The Celery task queue name for infrastructure tasks, which deploy, verify and destroy cloud, Kubernetes and DNS resources.",
        title="Infrastructure Tasks Celery Task Queue",
    )
    """
    The Celery queue of the tasks that create, verify and delete resources in the cloud, Kubernetes and DNS.

    These tasks can take many minutes, e.g. to create the node group of an LLMHost. They have their own queue and
    worker, so that they don't delay the tasks in :attr:`app_llmclient_tasks_celery_task_queue`.

    Environment variable: ``SMARTER_APP_INFRASTRUCTURE_TASKS_CELERY_TASK_QUEUE``

    :type: str
    :default: ``"infrastructure_celery_task_queue"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("app_infrastructure_tasks_celery_task_queue")
    def validate_app_infrastructure_tasks_celery_task_queue(cls, v: Optional[str]) -> str:
        """
        Validate :attr:`app_infrastructure_tasks_celery_task_queue`.

        :param v: The value.
        :returns: The name of the queue, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "app_infrastructure_tasks_celery_task_queue")

        if not isinstance(v, str):
            raise SmarterConfigurationError(
                f"infrastructure_tasks_celery_task_queue of type {type(v)} is not a str: {v}"
            )

        return v

    app_tools_tasks_celery_task_queue: str = Field(
        "tools_celery_task_queue",
        description="The Celery task queue name for LLM tool calls, which the tool worker, smarter-worker-tools, runs.",
        title="Tools Tasks Celery Task Queue",
    )
    """
    The Celery queue of tool calls, if :attr:`app_llmtool_tool_runner` is ``remote``.

    The tool worker, ``smarter-worker-tools``, runs them without access to the database or the platform's credentials
    (ADR-038). See :mod:`smarter.apps.backoffice.llmtool.runner`.

    Environment variable: ``SMARTER_APP_TOOLS_TASKS_CELERY_TASK_QUEUE``

    :type: str
    :default: ``"tools_celery_task_queue"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("app_tools_tasks_celery_task_queue")
    def validate_app_tools_tasks_celery_task_queue(cls, v: Optional[str]) -> str:
        """
        Validate :attr:`app_tools_tasks_celery_task_queue`.

        :param v: The value.
        :returns: The name of the queue, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "app_tools_tasks_celery_task_queue")
        if not isinstance(v, str):
            raise SmarterConfigurationError(f"app_tools_tasks_celery_task_queue of type {type(v)} is not a str: {v}")
        return v

    app_extensions_tasks_celery_task_queue: str = Field(
        "extensions_celery_task_queue",
        description="The Celery task queue name for Extensions' tool calls, which smarter-worker-extensions runs.",
        title="Extensions Tasks Celery Task Queue",
    )
    """
    The Celery queue of the tool calls of Extensions, if :attr:`app_llmtool_tool_runner` is ``remote``.

    An Extension is third-party code, so the Extension worker, ``smarter-worker-extensions``, runs its calls separately
    from those of other tools, each in its own process. Its Redis user can access only this queue, which protects the
    credentials in the other calls.

    The name must not start with that of :attr:`app_tools_tasks_celery_task_queue`, because the Redis user of the tool
    worker can access every key with that prefix.

    Environment variable: ``SMARTER_APP_EXTENSIONS_TASKS_CELERY_TASK_QUEUE``

    :type: str
    :default: ``"extensions_celery_task_queue"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("app_extensions_tasks_celery_task_queue")
    def validate_app_extensions_tasks_celery_task_queue(cls, v: Optional[str]) -> str:
        """
        Validate :attr:`app_extensions_tasks_celery_task_queue`.

        :param v: The value.
        :returns: The name of the queue, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "app_extensions_tasks_celery_task_queue")
        if not isinstance(v, str):
            raise SmarterConfigurationError(
                f"app_extensions_tasks_celery_task_queue of type {type(v)} is not a str: {v}"
            )
        return v

    app_tools_worker_queue: Optional[str] = Field(
        None,
        description=(
            "The queue that this tool worker consumes: the tools or the Extensions queue. Empty in every other "
            "process."
        ),
        title="Tool Worker Queue",
    )
    """
    The queue that a worker without a database consumes.

    It is set only in the tool worker and the Extension worker, which differ only in their queue. The queue determines
    which kind of tool call the worker accepts, the prefix of the keys in ``CELERY_BROKER_TRANSPORT_OPTIONS``, and the
    permissions that the worker verifies on startup. See :attr:`tool_worker_queue`.

    Environment variable: ``SMARTER_APP_TOOLS_WORKER_QUEUE``

    :type: Optional[str]
    :default: None
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("app_tools_worker_queue")
    def validate_app_tools_worker_queue(cls, v: Optional[str]) -> Optional[str]:
        """
        Validate :attr:`app_tools_worker_queue`.

        :param v: The value.
        :returns: The name of the queue, or None if the value is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return None
        if not isinstance(v, str):
            raise SmarterConfigurationError(f"app_tools_worker_queue of type {type(v)} is not a str: {v}")
        queue = v.strip()
        if not queue:
            return None
        return queue

    @property
    def tool_worker_queue(self) -> str:
        """
        The queue of a worker without a database: :attr:`app_tools_worker_queue`, or.

        :attr:`app_tools_tasks_celery_task_queue` if it isn't set.

        :type: str
        """
        if self.app_tools_worker_queue:
            return self.app_tools_worker_queue
        return self.app_tools_tasks_celery_task_queue

    app_llmtool_tool_runner: Literal["in_process", "remote"] = Field(
        "in_process",
        description=(
            "Where LLM tool calls run: in_process, in the app's own process, or remote, in the tool worker, "
            "smarter-worker-tools, which holds no credentials."
        ),
        title="LLM Tool Runner",
    )
    """
    Where tool calls run.

    - ``in_process``: in the process that handles the prompt.
    - ``remote``: in the tool worker, ``smarter-worker-tools``, or the Extension worker, ``smarter-worker-extensions``,
      which have access to neither the database nor the platform's credentials (ADR-038). The workers must be running.

    See :mod:`smarter.apps.backoffice.llmtool.runner`.

    Environment variable: ``SMARTER_APP_LLMTOOL_TOOL_RUNNER``

    :type: Literal["in_process", "remote"]
    :default: ``"in_process"``
    """


__all__ = ["TaskSettings"]
