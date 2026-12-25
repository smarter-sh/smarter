# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""
Settings for the databases and file stores that Smarter provides to users' apps (ADR-054).

They determine which MariaDB server hosts the apps' databases, and the default and maximum storage limits of each app.
"""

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
"""Pairs of settings: a default limit, and the maximum limit that the default must not exceed."""


class StorageSettings(BaseModel):
    """The location of the databases of users' apps, and the limits on the storage that each app may use."""

    app_storage_database_host: str = Field(
        "",
        description="The host of the MariaDB server that holds the apps' databases. Empty: the platform's own server.",
        examples=["app-databases.example.com"],
        title="App Database Host",
    )
    """
    The hostname of the MariaDB server that hosts the databases of users' apps.

    If empty, the platform's own server, :attr:`subsystem_sql_host`, is used, which requires no additional
    configuration. On a large platform, a dedicated server prevents a busy app from degrading the performance of Smarter
    itself.

    Set it with ``SMARTER_APP_STORAGE_DATABASE_HOST``.

    :type: str
    :default: Empty: the platform's own server.
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("app_storage_database_host")
    def validate_app_storage_database_host(cls, v: Optional[str]) -> str:
        """
        Validate ``app_storage_database_host``.

        :param v: The value to validate.
        :returns: The hostname, without surrounding whitespace, or an empty string if it is not set.
        :raises SmarterConfigurationError: If the value is not a string.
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
    The TCP port of the server that hosts the apps' databases, or 0 to use :attr:`subsystem_sql_port`.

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
    The default size limit of an app's database, in megabytes.

    It applies to an app whose manifest does not specify a limit.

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
    The maximum size limit, in megabytes, that a manifest may specify for an app's database.

    The default limit, :attr:`app_storage_database_default_mb`, must not exceed it.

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
    The default limit on the total size of an app's files, in megabytes.

    It applies to an app whose manifest does not specify a limit.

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
    The maximum limit, in megabytes, that a manifest may specify for the total size of an app's files.

    The default limit, :attr:`app_storage_files_default_mb`, must not exceed it.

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
        """
        Validate the database port and the storage limits.

        :param v: The value to validate. If it is empty, the setting's default is used.
        :param info: Pydantic's validation context, which identifies the setting.
        :returns: The value, as an integer.
        :raises SmarterConfigurationError: If the value is not an integer, or is less than 1, or less than 0 for the
            port.
        """
        name = str(info.field_name)
        minimum = 0 if name == "app_storage_database_port" else 1
        return parse_int_setting(name, v, field_default(cls, name), minimum=minimum)

    @model_validator(mode="after")
    def check_app_storage_limits(self) -> "StorageSettings":
        """
        Verify that no default limit exceeds the corresponding maximum limit.

        :returns: The settings, unchanged.
        :raises SmarterConfigurationError: If a default limit exceeds its maximum.
        """
        for default_name, maximum_name in STORAGE_LIMITS:
            if getattr(self, default_name) > getattr(self, maximum_name):
                raise SmarterConfigurationError(f"{default_name} is larger than {maximum_name}.")
        return self


__all__ = ["StorageSettings"]
