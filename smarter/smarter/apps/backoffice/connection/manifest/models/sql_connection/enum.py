"""
The database engines and authentication methods of a SqlConnection.

The validators of ``spec.connection.dbEngine`` and ``spec.connection.authenticationMethod`` accept these values and no
others. The Django model, :class:`~smarter.apps.backoffice.connection.models.SqlConnection`, uses the same values as the
choices of its fields.
"""

from enum import Enum

from smarter.lib.manifest.enum import SmarterEnumAbstract


class DbEngines(SmarterEnumAbstract):
    """
    The database engines that a SqlConnection manifest accepts, as paths of Django database backends.

    Django connects to a database through a backend and the driver that the backend imports. Smarter installs the driver
    of MySQL and MariaDB, PyMySQL. SQLite needs none. Any other engine needs its driver to be installed in the
    platform's image.
    """

    POSTGRES = "django.db.backends.postgresql"
    """PostgreSQL.

    It needs the driver psycopg, which Smarter doesn't install.
    """

    MYSQL = "django.db.backends.mysql"
    """MySQL and MariaDB.

    Smarter installs its driver.
    """

    ORACLE = "django.db.backends.oracle"
    """Oracle Database.

    It needs the driver oracledb, which Smarter doesn't install.
    """

    SQLITE = "django.db.backends.sqlite3"
    """SQLite, whose database is a file. Python includes its driver."""

    MSSQL = "django.db.backends.mssql"
    """Microsoft SQL Server.

    Django doesn't include a backend with this path.
    """

    SYBASE = "django.db.backends.sybase"
    """Sybase.

    Django doesn't include a backend with this path.
    """


DEFAULT_PORTS: dict[str, int] = {
    DbEngines.POSTGRES.value: 5432,
    DbEngines.MYSQL.value: 3306,
    DbEngines.ORACLE.value: 1521,
    DbEngines.MSSQL.value: 1433,
    DbEngines.SYBASE.value: 5000,
}
"""The port on which each database engine usually listens.

SQLite has none, since its database is a file.
"""


class DBMSAuthenticationMethods(Enum):
    """
    How a SqlConnection reaches its database and signs in to it: the values of ``spec.connection.authenticationMethod``.

    :meth:`SqlConnection.get_connection() <smarter.apps.backoffice.connection.models.SqlConnection.get_connection>`
    selects the way to connect with them.

    .. code-block:: python

        DBMSAuthenticationMethods.all()  # ["none", "tcpip", "tcpip_ssh", "ldap_user_pwd"]
    """

    NONE = "none"
    """Connect directly, like ``tcpip``."""

    TCPIP = "tcpip"
    """Connect directly to the database's host and port."""

    TCPIP_SSH = "tcpip_ssh"
    """Connect through an SSH server.

    See :mod:`smarter.apps.backoffice.connection.ssh`.
    """

    LDAP_USER_PWD = "ldap_user_pwd"
    """Connect directly to a database that verifies the username and password with LDAP."""

    @classmethod
    def choices(cls):
        """
        Return the authentication methods as Django model field choices.

        :returns: A list of ``(value, label)`` tuples, where the label is the member name in title case, e.g. ``("tcpip_ssh", "Tcpip Ssh")``.
        """
        return [(method.value, method.name.replace("_", " ").title()) for method in cls]

    @classmethod
    def all(cls):
        """
        Return the values of all authentication methods.

        :returns: A list of the authentication method values.
        """
        return [method.value for method in cls]
