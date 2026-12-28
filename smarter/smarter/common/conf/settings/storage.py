# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""
Configure the databases and file stores that the platform provides to users' applications.

An application that a user creates with Smarter App Builder can have a database and a store for files. They are the
resources Database and FileStore, and ADR-054 describes their design. The platform hosts them for all users, so an
operator needs to decide two things:

- **Where the databases are located.** By default, they are on the platform's own MariaDB server. A separate server
  prevents a busy application from slowing down the platform.
- **How much storage an application can use.** For each kind of storage, there is a default limit, for manifests that
  don't specify one, and a maximum, which no manifest can exceed.

The feature is turned on and off by :attr:`~smarter.common.conf.settings.features.FeatureSettings.app_storage_enable`.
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
"""Pairs of settings, the first of which must not exceed the second: a default limit, and its maximum."""


class StorageSettings(BaseModel):
    """
    Declare the server of users' databases, and the limits on the storage of each application.

    The host and port default to those of the platform's own database server, so a small platform needs no
    configuration. All limits are in megabytes. :meth:`check_app_storage_limits` verifies that each default is within
    its maximum.
    """

    app_storage_database_host: str = Field(
        "",
        description="The host of the MariaDB server that holds the apps' databases. Empty: the platform's own server.",
        examples=["app-databases.example.com"],
        title="App Database Host",
    )
    """
    The host name of the MariaDB server that contains the databases of users' applications.

    If it is empty, the platform's own server, ``subsystem_sql_host``, is used, which requires no additional
    configuration. On a large platform, a separate server prevents a busy application from degrading the performance of
    Smarter itself.

    Environment variable: ``SMARTER_APP_STORAGE_DATABASE_HOST``

    :type: str
    :default: An empty string, for the platform's own server
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("app_storage_database_host")
    def validate_app_storage_database_host(cls, v: Optional[str]) -> str:
        """
        Convert an empty value of :attr:`app_storage_database_host` to an empty string.

        :param v: The value.
        :returns: The host name without surrounding whitespace, or an empty string.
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
    The TCP port of the server that contains the databases of users' applications.

    If it is 0, the port of the platform's own server, ``subsystem_sql_port``, is used.

    Environment variable: ``SMARTER_APP_STORAGE_DATABASE_PORT``

    :type: int
    :default: 0
    :raises SmarterConfigurationError: If the value is not an integer from 0 to 65535.
    """

    app_storage_database_default_mb: int = Field(
        1024,
        ge=1,
        description="How many megabytes an app's database may hold, unless its manifest asks for less or more.",
        title="App Database Default Limit",
    )
    """
    The maximum size of an application's database, in megabytes, if its manifest doesn't specify one.

    Environment variable: ``SMARTER_APP_STORAGE_DATABASE_DEFAULT_MB``

    :type: int
    :default: 1024
    :raises SmarterConfigurationError: If the value is not a positive integer, or exceeds
        :attr:`app_storage_database_max_mb`.
    """

    app_storage_database_max_mb: int = Field(
        10240,
        ge=1,
        description="The most megabytes that a manifest may ask for: how much an app's database may hold.",
        title="App Database Largest Limit",
    )
    """
    The largest size, in megabytes, that a manifest can specify for an application's database.

    It protects the server, which all applications share, from a single one that uses up its storage.

    Environment variable: ``SMARTER_APP_STORAGE_DATABASE_MAX_MB``

    :type: int
    :default: 10240
    :raises SmarterConfigurationError: If the value is not a positive integer.
    """

    app_storage_files_default_mb: int = Field(
        5120,
        ge=1,
        description="How many megabytes an app's files may take up, unless its manifest asks for less or more.",
        title="App Files Default Limit",
    )
    """
    The maximum total size of an application's files, in megabytes, if its manifest doesn't specify one.

    Environment variable: ``SMARTER_APP_STORAGE_FILES_DEFAULT_MB``

    :type: int
    :default: 5120
    :raises SmarterConfigurationError: If the value is not a positive integer, or exceeds
        :attr:`app_storage_files_max_mb`.
    """

    app_storage_files_max_mb: int = Field(
        51200,
        ge=1,
        description="The most megabytes that a manifest may ask for: how much an app's files may take up.",
        title="App Files Largest Limit",
    )
    """
    The largest total size, in megabytes, that a manifest can specify for an application's files.

    It limits the cost of the storage that a single application can cause.

    Environment variable: ``SMARTER_APP_STORAGE_FILES_MAX_MB``

    :type: int
    :default: 51200
    :raises SmarterConfigurationError: If the value is not a positive integer.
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
        Convert the port and the limits to integers, and verify that they aren't too small.

        :param v: The value.
        :param info: The validation context, which contains the name of the field.
        :returns: The integer, or the default of the field if the value is empty.
        :raises SmarterConfigurationError: If the value is not an integer, or is less than 1, or less than 0 for the
            port.
        """
        name = str(info.field_name)
        minimum = 0 if name == "app_storage_database_port" else 1
        return parse_int_setting(name, v, field_default(cls, name), minimum=minimum)

    @model_validator(mode="after")
    def check_app_storage_limits(self) -> "StorageSettings":
        """
        Verify that no default limit exceeds its maximum.

        Otherwise, every application whose manifest doesn't specify a limit would be rejected.

        :returns: The settings, unchanged.
        :raises SmarterConfigurationError: If a default exceeds its maximum. The message names both settings.
        """
        for default_name, maximum_name in STORAGE_LIMITS:
            if getattr(self, default_name) > getattr(self, maximum_name):
                raise SmarterConfigurationError(f"{default_name} is larger than {maximum_name}.")
        return self


__all__ = ["StorageSettings"]
