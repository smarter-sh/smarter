"""
Database settings: the platform's MariaDB database, and the timeouts of its connections.

The database contains all resources of the platform, e.g. the LLMClients, accounts and charges. The connection is
configured with the ``SMARTER_SUBSYSTEM_SQL_*`` environment variables. See :mod:`smarter.common.conf.settings.database`.

The workers that execute third-party code have no database, so that such code can't read it. See :data:`DATABASES`.
"""

from smarter.common.conf import smarter_settings
from smarter.lib.typing import SmarterDictType

DATABASE_CONNECT_TIMEOUT = 5
"""Seconds to wait to connect to the platform's database before the request fails."""

DATABASE_OPTIONS: dict[str, str | int] = {
    "charset": "utf8mb4",
    "connect_timeout": DATABASE_CONNECT_TIMEOUT,
}
"""
The OPTIONS of the platform's database in every environment.

A query times out only when ``smarter_settings.database_read_timeout`` is set, which the Helm chart
does for the web server's pods. Migrations and other management commands can legitimately run longer.
"""
if smarter_settings.database_read_timeout:
    DATABASE_OPTIONS["read_timeout"] = smarter_settings.database_read_timeout
    DATABASE_OPTIONS["write_timeout"] = smarter_settings.database_read_timeout

DATABASES: dict[str, SmarterDictType] = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": smarter_settings.subsystem_sql_database,
        "USER": smarter_settings.subsystem_sql_user,
        "PASSWORD": (
            smarter_settings.subsystem_sql_password.get_secret_value()
            if smarter_settings.subsystem_sql_password
            else ""
        ),
        "HOST": smarter_settings.subsystem_sql_host,
        "PORT": str(smarter_settings.subsystem_sql_port),
        "OPTIONS": DATABASE_OPTIONS,
    }
}
"""
The connection to the platform's database, which is MariaDB.

MariaDB is the only database with which Smarter is tested.

All values come from ``smarter_settings``, i.e. from ``SMARTER_SUBSYSTEM_SQL_HOST``, ``SMARTER_SUBSYSTEM_SQL_PORT``,
``SMARTER_SUBSYSTEM_SQL_DATABASE``, ``SMARTER_SUBSYSTEM_SQL_USER`` and ``SMARTER_SUBSYSTEM_SQL_PASSWORD``. The defaults
are those of the ``smarter-mariadb`` service in ``docker-compose.yml``. Outside of the local environment, the password
has no default. On Kubernetes, the variables come from a Secret.

In a worker without a database (``SMARTER_DATABASE_UNAVAILABLE``), the backend is Django's dummy backend, which raises
``ImproperlyConfigured`` on any query.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#databases
"""
if smarter_settings.database_unavailable:
    DATABASES = {"default": {"ENGINE": "django.db.backends.dummy"}}
