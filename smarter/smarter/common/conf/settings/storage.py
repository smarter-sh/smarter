# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""The settings of the databases and files that Smarter keeps for its users' apps (ADR-054)."""

from typing import Optional, Union

from pydantic import BaseModel, Field, ValidationInfo, model_validator

from smarter.common.conf.const import THE_EMPTY_SET
from smarter.common.conf.util import (
    before_field_validator,
    field_default,
    parse_int_setting,
)
from smarter.common.exceptions import SmarterConfigurationError

STORAGE_LIMITS = (
    ("app_storage_database_default_mb", "app_storage_database_max_mb"),
    ("app_storage_files_default_mb", "app_storage_files_max_mb"),
)
"""Each pair of a default limit and the largest limit, which the default may not exceed."""


class StorageSettings(BaseModel):
    """Where Smarter keeps the databases of its users' apps, and how much each app may store."""

    app_storage_database_host: str = Field(
        "",
        description="The host of the MariaDB server that holds the apps' databases. Empty: the platform's own server.",
        examples=["app-databases.example.com"],
        title="App Database Host",
    )
    """
    The host of the MariaDB server that holds the databases of users' apps.

    By default it is the platform's own server, :attr:`subsystem_sql_host`, which needs no further setup. On a large
    platform a server of their own keeps a busy app from slowing Smarter down.

    Set it with ``SMARTER_APP_STORAGE_DATABASE_HOST``.

    :type: str
    :default: Empty: the platform's own server.
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("app_storage_database_host")
    def validate_app_storage_database_host(cls, v: Optional[str]) -> str:
        """Validates the `app_storage_database_host` field.

        Args:
            v (Optional[str]): The host to validate.
        Returns:
            str: The validated host, or empty.
        """
        if v in THE_EMPTY_SET:
            return ""
        if not isinstance(v, str):
            raise SmarterConfigurationError(f"app_storage_database_host of type {type(v)} is not a string.")
        return v.strip()

    app_storage_database_port: int = Field(
        0,
        ge=0,
        le=65535,
        description="The TCP port of the server that holds the apps' databases. 0: the platform's own server's port.",
        title="App Database Port",
    )
    """
    The TCP port of the server that holds the apps' databases, or 0 for :attr:`subsystem_sql_port`.

    Set it with ``SMARTER_APP_STORAGE_DATABASE_PORT``.

    :type: int
    :default: 0
    :raises SmarterConfigurationError: If the value is not an integer of at least 0.
    """

    app_storage_database_default_mb: int = Field(
        1024,
        ge=1,
        description="How many megabytes an app's database may hold, unless its manifest asks for less or more.",
        title="App Database Default Limit",
    )
    """
    How many megabytes an app's database may hold, unless its manifest says otherwise.

    Set it with ``SMARTER_APP_STORAGE_DATABASE_DEFAULT_MB``.

    :type: int
    :default: 1024
    :raises SmarterConfigurationError: If the value is not an integer of at least 1.
    """

    app_storage_database_max_mb: int = Field(
        10240,
        ge=1,
        description="The most megabytes that a manifest may ask for: how much an app's database may hold.",
        title="App Database Largest Limit",
    )
    """
    The most megabytes that a manifest may ask for: how much an app's database may hold.

    Set it with ``SMARTER_APP_STORAGE_DATABASE_MAX_MB``.

    :type: int
    :default: 10240
    :raises SmarterConfigurationError: If the value is not an integer of at least 1.
    """

    app_storage_files_default_mb: int = Field(
        5120,
        ge=1,
        description="How many megabytes an app's files may take up, unless its manifest asks for less or more.",
        title="App Files Default Limit",
    )
    """
    How many megabytes an app's files may take up, unless its manifest says otherwise.

    Set it with ``SMARTER_APP_STORAGE_FILES_DEFAULT_MB``.

    :type: int
    :default: 5120
    :raises SmarterConfigurationError: If the value is not an integer of at least 1.
    """

    app_storage_files_max_mb: int = Field(
        51200,
        ge=1,
        description="The most megabytes that a manifest may ask for: how much an app's files may take up.",
        title="App Files Largest Limit",
    )
    """
    The most megabytes that a manifest may ask for: how much an app's files may take up.

    Set it with ``SMARTER_APP_STORAGE_FILES_MAX_MB``.

    :type: int
    :default: 51200
    :raises SmarterConfigurationError: If the value is not an integer of at least 1.
    """

    @before_field_validator(
        "app_storage_database_port",
        "app_storage_database_default_mb",
        "app_storage_database_max_mb",
        "app_storage_files_default_mb",
        "app_storage_files_max_mb",
    )
    def parse_app_storage_integers(cls, v: Optional[Union[int, str]], info: ValidationInfo) -> int:
        """Validates the port and the limits.

        Args:
            v (Optional[Union[int, str]]): The value to validate.
            info (ValidationInfo): Which setting it is.
        Returns:
            int: The validated value.
        """
        name = str(info.field_name)
        minimum = 0 if name == "app_storage_database_port" else 1
        return parse_int_setting(name, v, field_default(cls, name), minimum=minimum)

    @model_validator(mode="after")
    def check_app_storage_limits(self) -> "StorageSettings":
        """
        Check that no default limit is larger than the largest limit.

        :returns: The settings.
        :raises SmarterConfigurationError: If one is.
        """
        for default_name, maximum_name in STORAGE_LIMITS:
            if getattr(self, default_name) > getattr(self, maximum_name):
                raise SmarterConfigurationError(f"{default_name} is larger than {maximum_name}.")
        return self


__all__ = ["StorageSettings"]
