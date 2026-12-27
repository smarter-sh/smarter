# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""The settings of Redis, and the expiration times of cached data."""

from typing import Annotated, Optional, Union

from pydantic import BaseModel, Field, SecretStr, model_validator

from smarter.common.conf.const import THE_EMPTY_SET
from smarter.common.conf.credentials import HeldBy
from smarter.common.conf.env import is_missing_value
from smarter.common.conf.util import (
    before_field_validator,
    field_default,
    has_field,
    input_value,
    parse_int_setting,
    with_derived_default,
)
from smarter.common.const import SmarterEnvironments, SmarterKubernetesPodKinds
from smarter.common.exceptions import SmarterConfigurationError


# pylint: disable=too-few-public-methods
class RedisAclUsers:
    """
    The Redis users of the platform (ADR-030).

    The tool worker and the Extension worker, which run code that the platform doesn't control, each have a user with
    limited permissions. All other pods are Redis's ``default`` user. The permissions are defined in the Helm chart
    (``redis.master.preExecCmds``) and in docker-compose. The passwords in this class are only those of docker-compose,
    and smarter-infrastructure generates those of the deployed environments.
    """

    TOOL_WORKER = "tools"
    """
    The user of the tool worker, ``smarter-worker-tools``.

    Its permissions are limited to its own queue and results, the archives of Extensions, and a few cache keys.
    """

    EXTENSION_WORKER = "extensions"
    """
    The user of the Extension worker, ``smarter-worker-extensions``.

    Its permissions are limited to its own queue and results, and the archives of Extensions. It can't read the queue of
    the tool worker, whose tasks contain credentials.
    """

    LOCAL_DEFAULT_PASSWORD = "smarter"
    """The password of the ``default`` user in docker-compose."""

    LOCAL_TOOL_WORKER_PASSWORD = "smarter-tools"
    """The password of :attr:`TOOL_WORKER` in docker-compose."""

    LOCAL_EXTENSION_WORKER_PASSWORD = "smarter-extensions"
    """The password of :attr:`EXTENSION_WORKER` in docker-compose."""


class CacheSettings(BaseModel):
    """The Redis credentials, and the expiration times of cached data."""

    subsystem_redis_username: Optional[str] = Field(
        None,
        description="The Redis ACL user that this process authenticates as, or empty for Redis's default user.",
        examples=["tools"],
        title="Redis Username",
    )
    """
    The Redis user that the process authenticates as.

    See :class:`RedisAclUsers`.

    Environment variable: ``SMARTER_SUBSYSTEM_REDIS_USERNAME``

    :type: Optional[str]
    :default: None, which is Redis's ``default`` user
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("subsystem_redis_username")
    def validate_subsystem_redis_username(cls, v: Optional[str]) -> Optional[str]:
        """
        Validate :attr:`subsystem_redis_username`.

        :param v: The value.
        :returns: The username, or None if the value is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET or is_missing_value(v):
            return None
        if not isinstance(v, str):
            raise SmarterConfigurationError(f"subsystem_redis_username of type {type(v)} is not a str")
        username = v.strip()
        if not username:
            return None
        return username

    # the one credential that the tool worker and the Extension worker may hold: their own Redis user's password.
    subsystem_redis_password: Annotated[Optional[SecretStr], HeldBy(*SmarterKubernetesPodKinds.all)] = Field(
        None,
        description="The password of the platform's Redis: the Celery broker, the cache and the sessions.",
        examples=["your-redis-password"],
        title="Redis Password",
    )
    """
    The password of the Redis user.

    Redis contains the Celery queues, the RedBeat schedule, the cache and the user sessions. The password is required in
    deployed environments. See :meth:`~smarter.common.conf.settings.Settings.require_redis_password`.
    smarter-infrastructure generates it, and the Helm chart reads it from the Kubernetes Secret
    ``smarter-redis-password``.

    Environment variable: ``SMARTER_SUBSYSTEM_REDIS_PASSWORD``

    :type: Optional[SecretStr]
    :default: The password in docker-compose in the local environment, or else None. See :meth:`derive_cache_defaults`.
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("subsystem_redis_password")
    def validate_subsystem_redis_password(cls, v: Optional[Union[SecretStr, str]]) -> Optional[SecretStr]:
        """
        Validate :attr:`subsystem_redis_password`.

        :param v: The value.
        :returns: The password, or None if the value is empty or a placeholder.
        :raises SmarterConfigurationError: If the value is not a SecretStr.
        """
        if v in THE_EMPTY_SET:
            v = field_default(cls, "subsystem_redis_password")
        if isinstance(v, str):
            v = SecretStr(v)
        if is_missing_value(v):
            return None
        if not isinstance(v, SecretStr):
            raise SmarterConfigurationError(f"subsystem_redis_password of type {type(v)} is not a SecretStr")
        return v

    @model_validator(mode="before")
    @classmethod
    def derive_cache_defaults(cls, data: object) -> object:
        """
        Derive the default of :attr:`subsystem_redis_password` in the local environment.

        :param data: The input data.
        :returns: The data, including the derived default.
        """
        if not has_field(cls, "environment"):
            return data
        environment = input_value(cls, data, "environment")
        if environment != SmarterEnvironments.LOCAL:
            return data
        return with_derived_default(data, "subsystem_redis_password", RedisAclUsers.LOCAL_DEFAULT_PASSWORD)

    subsystem_cache_expiration: int = Field(
        60 * 1,
        gt=0,
        description="The cache expiration time in seconds for cached data.",
        title="Cache Expiration",
    )
    """
    The default expiration time of cached views, in seconds.

    Environment variable: ``SMARTER_SUBSYSTEM_CACHE_EXPIRATION``

    :type: int
    :default: 60
    :raises SmarterConfigurationError: If the value is not a positive integer.
    """

    @before_field_validator("subsystem_cache_expiration")
    def parse_subsystem_cache_expiration(cls, v: Optional[Union[int, str]]) -> int:
        """
        Validate :attr:`subsystem_cache_expiration`.

        :param v: The value.
        :returns: The number of seconds, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not an integer, or is negative.
        """
        return parse_int_setting(
            "subsystem_cache_expiration", v, field_default(cls, "subsystem_cache_expiration"), minimum=0
        )

    subsystem_cache_chat_expiration: int = Field(
        60 * 5,
        gt=0,
        description="The prompt cache expiration time in seconds for cached prompt data.",
        title="Prompt Cache Expiration",
    )
    """
    The expiration time of cached Prompts, in seconds.

    See :class:`smarter.apps.backoffice.prompt.models.PromptHelper`.

    Environment variable: ``SMARTER_SUBSYSTEM_CACHE_CHAT_EXPIRATION``

    :type: int
    :default: 300
    :raises SmarterConfigurationError: If the value is not a positive integer.
    """

    @before_field_validator("subsystem_cache_chat_expiration")
    def parse_subsystem_cache_chat_expiration(cls, v: Optional[Union[int, str]]) -> int:
        """
        Validate :attr:`subsystem_cache_chat_expiration`.

        :param v: The value.
        :returns: The number of seconds, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not an integer, or is negative.
        """
        return parse_int_setting(
            "subsystem_cache_chat_expiration", v, field_default(cls, "subsystem_cache_chat_expiration"), minimum=0
        )

    subsystem_cache_prompt_response_expiration: int = Field(
        60 * 60,
        ge=0,
        description="Seconds to cache the LLM's answer to the first message of a conversation. 0 disables the cache.",
        title="Prompt Response Cache Expiration",
    )
    """
    The expiration time of cached answers to the first message of a conversation, in seconds, or 0 to disable the cache.

    The answer to a later message depends on the conversation, and is never cached. See
    :mod:`smarter.apps.backoffice.harness.prompt_cache`.

    Environment variable: ``SMARTER_SUBSYSTEM_CACHE_PROMPT_RESPONSE_EXPIRATION``

    :type: int
    :default: 3600
    :raises SmarterConfigurationError: If the value is not an integer, or is negative.
    """

    @before_field_validator("subsystem_cache_prompt_response_expiration")
    def parse_subsystem_cache_prompt_response_expiration(cls, v: Optional[Union[int, str]]) -> int:
        """
        Validate :attr:`subsystem_cache_prompt_response_expiration`.

        :param v: The value.
        :returns: The number of seconds, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not an integer, or is negative.
        """
        return parse_int_setting(
            "subsystem_cache_prompt_response_expiration",
            v,
            field_default(cls, "subsystem_cache_prompt_response_expiration"),
            minimum=0,
        )

    subsystem_cache_listview_expiration: int = Field(
        24 * 60 * 60,
        gt=0,
        description="The cache expiration time in seconds for the pages of the web console's list views.",
        title="List View Cache Expiration",
    )
    """
    The expiration time of the cached pages of the web console's resource lists, in seconds.

    Saving or deleting a resource invalidates the pages immediately. See
    :mod:`smarter.apps.core.account.api.web.listview`. The expiration time applies only to changes that don't send
    Django's signals, e.g. ``QuerySet.update()``.

    Environment variable: ``SMARTER_SUBSYSTEM_CACHE_LISTVIEW_EXPIRATION``

    :type: int
    :default: 86400
    :raises SmarterConfigurationError: If the value is not a positive integer.
    """

    @before_field_validator("subsystem_cache_listview_expiration")
    def parse_subsystem_cache_listview_expiration(cls, v: Optional[Union[int, str]]) -> int:
        """
        Validate :attr:`subsystem_cache_listview_expiration`.

        :param v: The value.
        :returns: The number of seconds, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not an integer, or is negative.
        """
        return parse_int_setting(
            "subsystem_cache_listview_expiration",
            v,
            field_default(cls, "subsystem_cache_listview_expiration"),
            minimum=0,
        )

    subsystem_cache_llm_client_expiration: int = Field(
        60 * 5,
        gt=0,
        description="The llmclient cache expiration time in seconds for cached llmclient data.",
        title="LLMClient Cache Expiration",
    )
    """
    The expiration time of cached LLMClients, in seconds.

    Environment variable: ``SMARTER_SUBSYSTEM_CACHE_LLM_CLIENT_EXPIRATION``

    :type: int
    :default: 300
    :raises SmarterConfigurationError: If the value is not a positive integer.
    """

    @before_field_validator("subsystem_cache_llm_client_expiration")
    def parse_subsystem_cache_llm_client_expiration(cls, v: Optional[Union[int, str]]) -> int:
        """
        Validate :attr:`subsystem_cache_llm_client_expiration`.

        :param v: The value.
        :returns: The number of seconds, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not an integer, or is negative.
        """
        return parse_int_setting(
            "subsystem_cache_llm_client_expiration",
            v,
            field_default(cls, "subsystem_cache_llm_client_expiration"),
            minimum=0,
        )


__all__ = [
    "RedisAclUsers",
    "CacheSettings",
]
