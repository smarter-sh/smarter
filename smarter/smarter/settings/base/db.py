"""Database settings: the platform's MariaDB database and its connection options."""

from smarter.common.conf import smarter_settings
from smarter.lib.typing import SmarterDictType

# Database
# https://docs.djangoproject.com/en/6.0/ref/settings/#databases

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
The Django database configuration for Smarter, using MariaDB as the database backend.

Smarter **should** be able to support other common Sql databases supported by Django
with minimal or no changes, but MariaDB is the recommended and tested database backend.

Every value comes from smarter_settings: ``SMARTER_SUBSYSTEM_SQL_HOST``, ``SMARTER_SUBSYSTEM_SQL_PORT``,
``SMARTER_SUBSYSTEM_SQL_DATABASE``, ``SMARTER_SUBSYSTEM_SQL_USER`` and ``SMARTER_SUBSYSTEM_SQL_PASSWORD``. Their defaults are
docker-compose.yml's smarter-mariadb service. Outside the local environment the password has no default.

These credentials are created for you by the Smarter Terraform scripts when deploying
the Smarter platform.

For cloud deployments the chain of custody for database credentials should be:

Kubernetes Secret -> environment variable -> smarter_settings -> Django DATABASES.

In a worker without a database (``SMARTER_DATABASE_UNAVAILABLE``), which runs third-party code, there is no
database to connect to: Django's dummy backend raises ``ImproperlyConfigured`` on any query.

See:

- https://docs.djangoproject.com/en/6.0/ref/settings/#databases
- https://github.com/smarter-sh/smarter-infrastructure
"""
if smarter_settings.database_unavailable:
    DATABASES = {"default": {"ENGINE": "django.db.backends.dummy"}}
