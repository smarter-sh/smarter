# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""
Configure the connection to the platform's MariaDB or MySQL database.

The database contains all resources, accounts, prompts and the journal. Django's ``DATABASES`` setting is derived from
these settings in :mod:`smarter.settings.base.db`. The defaults match docker-compose, so local development needs no
configuration.

There are three database users, so that each process has only the permissions that it needs:

- :attr:`~DatabaseSettings.subsystem_sql_user` is the user of the platform itself.
- :attr:`~DatabaseSettings.subsystem_sql_root_username` is the administrator of the server, which only the
  initialization and backup Jobs use.
- A read-only user for the backup Job has the password :attr:`~DatabaseSettings.subsystem_sql_backup_password`.

Some kinds of pod have no database at all, because they run code that the platform doesn't control.
:attr:`~DatabaseSettings.database_unavailable` identifies them.
"""

from typing import Annotated, Optional, Union

from pydantic import Field, SecretStr, model_validator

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
from smarter.common.const import (
    SmarterEnvironments,
    SmarterKubernetesPodKinds,
    SmarterPodCapabilities,
)
from smarter.common.exceptions import SmarterConfigurationError

from .platform import PlatformSettings
from .security import is_tool_worker


class DatabaseSettings(PlatformSettings):
    """
    Declare the host, the credentials and the timeout of the platform's database.

    The class also answers whether the current process uses the database. Check :attr:`connects_to_platform_database` in
    code that also runs in the workers without a database:

    .. code-block:: python

        from smarter.common.conf import smarter_settings

        if smarter_settings.connects_to_platform_database:
            ...

    The databases of users' applications have settings of their own. See :mod:`smarter.common.conf.settings.storage`.
    """

    subsystem_sql_root_username: str = Field(
        "root",
        description="The database server's administrator, whom manage.py load_from_github --run_scripts passes to a repository's scripts.",
        examples=["root"],
        title="MySQL Root Username",
    )
    """
    The username of the database server's administrator.

    The platform itself doesn't need the administrator. ``manage.py load_from_github --run_scripts`` passes the name to
    the scripts of a repository, e.g. to create the database of Stackademy.

    Environment variable: ``SMARTER_SUBSYSTEM_SQL_ROOT_USERNAME``

    :type: str
    :default: ``"root"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("subsystem_sql_root_username")
    def validate_subsystem_sql_root_username(cls, v: Optional[str]) -> str:
        """
        Replace an empty :attr:`subsystem_sql_root_username` with the default.

        :param v: The value.
        :returns: The username, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            v = field_default(cls, "subsystem_sql_root_username")
        if not isinstance(v, str) or not v:
            raise SmarterConfigurationError(f"sql_root_username of type {type(v)} is not a non-empty string.")
        return v

    subsystem_sql_root_password: Annotated[Optional[SecretStr], HeldBy(*SmarterPodCapabilities.database_admin)] = Field(
        None,
        description="The password of the database server's administrator, sql_root_username.",
        examples=["your-root-password"],
        title="MySQL Root Password",
    )
    """
    The password of :attr:`subsystem_sql_root_username`.

    ``manage.py load_from_github --run_scripts`` passes it to scripts in the environment variable ``MYSQL_PWD``, which
    the MariaDB and MySQL clients read, and not on the command line.

    Environment variable: ``SMARTER_SUBSYSTEM_SQL_ROOT_PASSWORD``

    :type: Optional[SecretStr]
    :default: None
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("subsystem_sql_root_password")
    def validate_subsystem_sql_root_password(cls, v: Optional[SecretStr]) -> Optional[SecretStr]:
        """
        Convert an empty value or a placeholder of :attr:`subsystem_sql_root_password` to None.

        :param v: The value.
        :returns: The password, or None if the value is empty or a placeholder.
        :raises SmarterConfigurationError: If the value is not a SecretStr.
        """
        if v in THE_EMPTY_SET:
            v = field_default(cls, "subsystem_sql_root_password")
        if is_missing_value(v):
            return None
        if not isinstance(v, SecretStr):
            raise SmarterConfigurationError(f"sql_root_password of type {type(v)} is not a SecretStr")
        return v

    subsystem_sql_backup_password: Annotated[Optional[SecretStr], HeldBy(*SmarterPodCapabilities.database_admin)] = (
        Field(
            None,
            description="The password of the read-only account that the nightly database backup dumps the database as.",
            examples=["your-backup-password"],
            title="MySQL Backup Password",
        )
    )
    """
    The password of the read-only account with which the backup Job dumps the database.

    Only the shell scripts of the Helm chart use it. The init Job creates the account. If the password isn't set, the
    backup Job uses :attr:`subsystem_sql_root_password`. The setting exists so that
    :mod:`smarter.common.conf.credentials` can determine which pods receive the password.

    Environment variable: ``SMARTER_SUBSYSTEM_SQL_BACKUP_PASSWORD``

    :type: Optional[SecretStr]
    :default: None
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("subsystem_sql_backup_password")
    def validate_subsystem_sql_backup_password(cls, v: Optional[SecretStr]) -> Optional[SecretStr]:
        """
        Convert an empty value or a placeholder of :attr:`subsystem_sql_backup_password` to None.

        :param v: The value.
        :returns: The password, or None if the value is empty or a placeholder.
        :raises SmarterConfigurationError: If the value is not a SecretStr.
        """
        if v in THE_EMPTY_SET:
            v = field_default(cls, "subsystem_sql_backup_password")
        if is_missing_value(v):
            return None
        if not isinstance(v, SecretStr):
            raise SmarterConfigurationError(f"sql_backup_password of type {type(v)} is not a SecretStr")
        return v

    subsystem_sql_host: str = Field(
        "smarter-mariadb",
        description="The host name of the platform's database server.",
        examples=["smarter-mariadb", "mysql.example.com"],
        title="MySQL Host",
    )
    """
    The host name of the database server.

    Environment variable: ``SMARTER_SUBSYSTEM_SQL_HOST``

    :type: str
    :default: ``"smarter-mariadb"``, the service in docker-compose
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("subsystem_sql_host")
    def validate_subsystem_sql_host(cls, v: Optional[str]) -> str:
        """
        Replace an empty value or a placeholder of :attr:`subsystem_sql_host` with the default.

        :param v: The value.
        :returns: The host, or the default if the value is empty or a placeholder.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET or is_missing_value(v):
            v = field_default(cls, "subsystem_sql_host")
        if not isinstance(v, str) or not v.strip():
            raise SmarterConfigurationError(f"sql_host of type {type(v)} is not a non-empty string.")
        return v.strip()

    subsystem_sql_port: int = Field(
        3306,
        ge=1,
        le=65535,
        description="The TCP port of the platform's database server.",
        examples=[3306],
        title="MySQL Port",
    )
    """
    The TCP port of the database server.

    Environment variable: ``SMARTER_SUBSYSTEM_SQL_PORT``

    :type: int
    :default: 3306
    :raises SmarterConfigurationError: If the value is not an integer from 1 to 65535.
    """

    @before_field_validator("subsystem_sql_port")
    def validate_subsystem_sql_port(cls, v: Optional[Union[int, str]]) -> int:
        """
        Convert :attr:`subsystem_sql_port` to an integer, and verify its range.

        :param v: The value.
        :returns: The port, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not an integer from 1 to 65535.
        """
        return parse_int_setting(
            "subsystem_sql_port", v, field_default(cls, "subsystem_sql_port"), minimum=1, maximum=65535
        )

    subsystem_sql_database: str = Field(
        "smarter",
        description="The name of the platform's database.",
        examples=["smarter"],
        title="MySQL Database",
    )
    """
    The name of the platform's database on the server.

    The database and its user must exist before the platform starts. docker-compose and the Helm chart create them.

    Environment variable: ``SMARTER_SUBSYSTEM_SQL_DATABASE``

    :type: str
    :default: ``"smarter"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("subsystem_sql_database")
    def validate_subsystem_sql_database(cls, v: Optional[str]) -> str:
        """
        Replace an empty value or a placeholder of :attr:`subsystem_sql_database` with the default.

        :param v: The value.
        :returns: The name, or the default if the value is empty or a placeholder.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET or is_missing_value(v):
            v = field_default(cls, "subsystem_sql_database")
        if not isinstance(v, str) or not v.strip():
            raise SmarterConfigurationError(f"sql_database of type {type(v)} is not a non-empty string.")
        return v.strip()

    subsystem_sql_user: str = Field(
        "smarter",
        description="The database user that the platform connects as.",
        examples=["smarter"],
        title="MySQL User",
    )
    """
    The database user with which the platform connects.

    It needs all permissions on :attr:`subsystem_sql_database`, because Django's migrations create and change tables.

    Environment variable: ``SMARTER_SUBSYSTEM_SQL_USER``

    :type: str
    :default: ``"smarter"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("subsystem_sql_user")
    def validate_subsystem_sql_user(cls, v: Optional[str]) -> str:
        """
        Replace an empty value or a placeholder of :attr:`subsystem_sql_user` with the default.

        :param v: The value.
        :returns: The username, or the default if the value is empty or a placeholder.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET or is_missing_value(v):
            v = field_default(cls, "subsystem_sql_user")
        if not isinstance(v, str) or not v.strip():
            raise SmarterConfigurationError(f"sql_user of type {type(v)} is not a non-empty string.")
        return v.strip()

    subsystem_sql_password: Annotated[Optional[SecretStr], HeldBy(*SmarterKubernetesPodKinds.with_database)] = Field(
        None,
        description="The password of sql_user, the database user that the platform connects as.",
        examples=["your-database-password"],
        title="MySQL Password",
    )
    """
    The password of :attr:`subsystem_sql_user`.

    Environment variable: ``SMARTER_SUBSYSTEM_SQL_PASSWORD``

    :type: Optional[SecretStr]
    :default: The password in docker-compose in the local environment, or else None. See
        :meth:`derive_database_defaults`.
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("subsystem_sql_password")
    def validate_subsystem_sql_password(cls, v: Optional[Union[SecretStr, str]]) -> Optional[SecretStr]:
        """
        Convert an empty value or a placeholder of :attr:`subsystem_sql_password` to None.

        :param v: The value.
        :returns: The password, or None if the value is empty or a placeholder.
        :raises SmarterConfigurationError: If the value is not a SecretStr.
        """
        if v in THE_EMPTY_SET:
            v = field_default(cls, "subsystem_sql_password")
        if isinstance(v, str):
            v = SecretStr(v)
        if is_missing_value(v):
            return None
        if not isinstance(v, SecretStr):
            raise SmarterConfigurationError(f"sql_password of type {type(v)} is not a SecretStr")
        return v

    @model_validator(mode="before")
    @classmethod
    def derive_database_defaults(cls, data: object) -> object:
        """
        Use the password in docker-compose if the environment is local and the operator hasn't set one.

        The workers without a database receive no password, because they verify that they have no credentials.

        :param data: The input data of all settings, before validation.
        :returns: The data, including the password. It is unchanged in a deployed environment.
        """
        if not has_field(cls, "environment"):
            return data
        if is_tool_worker():
            return data
        environment = input_value(cls, data, "environment")
        if environment != SmarterEnvironments.LOCAL:
            return data
        return with_derived_default(data, "subsystem_sql_password", "smarter")

    database_read_timeout: int = Field(
        0,
        ge=0,
        description=(
            "The seconds that a query of the platform's database may wait for the server's reply before it fails. "
            "0 for no timeout."
        ),
        title="Database Read Timeout",
    )
    """
    The number of seconds to wait for the answer to a query, or 0 to wait indefinitely.

    The timeout applies both to sending a query and to receiving its result. Without one, a query that is never answered
    blocks a thread of the web server forever, so the Helm chart sets a timeout for the web server. It doesn't for other
    pods, because migrations and management commands can take longer. The timeout for connecting is
    :data:`smarter.settings.base.db.DATABASE_CONNECT_TIMEOUT`.

    Environment variable: ``SMARTER_DATABASE_READ_TIMEOUT``

    :type: int
    :default: 0
    :raises SmarterConfigurationError: If the value is not a non-negative integer.
    """

    database_unavailable: bool = Field(
        False,
        description=(
            "True in a process that has no platform database: the tool worker. Waffle switches are then off, "
            "without a query."
        ),
        title="Database Unavailable",
    )
    """
    Whether the process has no database, which is the case for the tool worker and the Extension worker (ADR-038).

    All Waffle switches are then off, and aren't read from the database. The Helm chart sets this variable.

    Environment variable: ``SMARTER_DATABASE_UNAVAILABLE``

    :type: bool
    :default: False
    """

    @property
    def connects_to_platform_database(self) -> bool:
        """
        Whether Django connects to the platform's database in this kind of pod.

        It is True for
        :attr:`SmarterKubernetesPodKinds.platform_database_users <smarter.common.const.SmarterKubernetesPodKinds.platform_database_users>`,
        and if ``SERVICE_TYPE`` isn't set, e.g. in ``manage.py shell``. Where it is False, all Waffle switches are off.

        :type: bool
        """
        if self.database_unavailable:
            return False
        kind = self.service_type
        if kind is None:
            return True
        return kind in SmarterKubernetesPodKinds.platform_database_users

    @before_field_validator("database_read_timeout")
    def parse_database_read_timeout(cls, v: Optional[Union[int, str]]) -> int:
        """
        Convert :attr:`database_read_timeout` to an integer.

        :param v: The value.
        :returns: The number of seconds, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not an integer.
        """
        return parse_int_setting("database_read_timeout", v, field_default(cls, "database_read_timeout"))


__all__ = ["DatabaseSettings"]
