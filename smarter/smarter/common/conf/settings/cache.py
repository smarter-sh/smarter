# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""
Configure the access to Redis, and determine how long data is cached.

Redis is a central component of the platform. It contains the queues of the Celery workers, the schedule of periodic
tasks, the sessions of signed-in users and the cache. If it isn't available, the platform doesn't work.

The expiration times are a compromise. A long one reduces the load of the database and the cost of LLM requests, and a
short one ensures that changes take effect soon. Most changes to a resource also invalidate its cache entries
immediately, so the expiration times mainly affect changes that bypass Django's signals.

``CACHES``, ``CELERY_BROKER_URL`` and the related Django settings are derived from these. See :mod:`smarter.settings`.
"""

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
    Name the Redis users of the platform, and their passwords in local development (ADR-030).

    A Redis user can access only the keys that its access control list (ACL) permits. The tool worker and the Extension
    worker run code that the platform doesn't control, so each has a user of its own with minimal permissions. All other
    pods authenticate as Redis's ``default`` user, which has full access.

    The permissions are defined in the Helm chart (``redis.master.preExecCmds``) and in docker-compose. The passwords
    here are only those of docker-compose. For deployed environments, smarter-infrastructure generates random ones.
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
    """
    Declare the Redis credentials, and the expiration times of cached data.

    All expiration times are in seconds. In local development, the password has a default that matches docker-compose,
    so no configuration is needed.
    """

    subsystem_redis_username: Optional[str] = Field(
        None,
        description="The Redis ACL user that this process authenticates as, or empty for Redis's default user.",
        examples=["tools"],
        title="Redis Username",
    )
    """
    The Redis user with which the process authenticates itself, e.g. ``tools``.

    It is set only for the workers that run code from users or third parties. See :class:`RedisAclUsers`.

    Environment variable: ``SMARTER_SUBSYSTEM_REDIS_USERNAME``

    :type: Optional[str]
    :default: None, for Redis's ``default`` user
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("subsystem_redis_username")
    def validate_subsystem_redis_username(cls, v: Optional[str]) -> Optional[str]:
        """
        Convert an empty value or a placeholder of :attr:`subsystem_redis_username` to None.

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
        Convert an empty value or a placeholder of :attr:`subsystem_redis_password` to None.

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
        Use the password in docker-compose if the environment is local and the operator hasn't set one.

        :param data: The input data of all settings, before validation.
        :returns: The data, including the password. It is unchanged in a deployed environment, where the password is
            required.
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
    The expiration time, in seconds, of cached data that has no setting of its own.

    Environment variable: ``SMARTER_SUBSYSTEM_CACHE_EXPIRATION``

    :type: int
    :default: 60
    :raises SmarterConfigurationError: If the value is not a positive integer.
    """

    @before_field_validator("subsystem_cache_expiration")
    def parse_subsystem_cache_expiration(cls, v: Optional[Union[int, str]]) -> int:
        """
        Convert :attr:`subsystem_cache_expiration` to an integer.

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
    The expiration time, in seconds, of the Prompt of a chat session.

    A chat requests its Prompt for every message. See :class:`smarter.apps.backoffice.prompt.models.PromptHelper`.

    Environment variable: ``SMARTER_SUBSYSTEM_CACHE_CHAT_EXPIRATION``

    :type: int
    :default: 300
    :raises SmarterConfigurationError: If the value is not a positive integer.
    """

    @before_field_validator("subsystem_cache_chat_expiration")
    def parse_subsystem_cache_chat_expiration(cls, v: Optional[Union[int, str]]) -> int:
        """
        Convert :attr:`subsystem_cache_chat_expiration` to an integer.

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
    The expiration time, in seconds, of the LLM's answer to the first message of a conversation.

    Many conversations begin with the same message, e.g. with an example prompt of the LLMClient, and a cached answer is
    immediate and free of charge. The answer to a later message depends on the conversation, and is never cached. The
    value 0 disables this cache. See :mod:`smarter.apps.backoffice.harness.prompt_cache`.

    Environment variable: ``SMARTER_SUBSYSTEM_CACHE_PROMPT_RESPONSE_EXPIRATION``

    :type: int
    :default: 3600
    :raises SmarterConfigurationError: If the value is not an integer, or is negative.
    """

    @before_field_validator("subsystem_cache_prompt_response_expiration")
    def parse_subsystem_cache_prompt_response_expiration(cls, v: Optional[Union[int, str]]) -> int:
        """
        Convert :attr:`subsystem_cache_prompt_response_expiration` to an integer.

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
        Convert :attr:`subsystem_cache_listview_expiration` to an integer.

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
    The expiration time, in seconds, of an LLMClient.

    The platform needs the LLMClient for every request to its domain, including each message of a chat.

    Environment variable: ``SMARTER_SUBSYSTEM_CACHE_LLM_CLIENT_EXPIRATION``

    :type: int
    :default: 300
    :raises SmarterConfigurationError: If the value is not a positive integer.
    """

    @before_field_validator("subsystem_cache_llm_client_expiration")
    def parse_subsystem_cache_llm_client_expiration(cls, v: Optional[Union[int, str]]) -> int:
        """
        Convert :attr:`subsystem_cache_llm_client_expiration` to an integer.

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
