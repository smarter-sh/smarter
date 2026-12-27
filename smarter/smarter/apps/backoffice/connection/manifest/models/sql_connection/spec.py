"""
The Pydantic models of the ``spec`` section in the manifest of a SqlConnection.

:class:`SAMSqlConnectionSpec` is the section, and :class:`Connection` its ``connection`` field, whose validators reject
an invalid host, port, authentication method or certificate before anything is saved. The Django model that stores the
settings is :class:`smarter.apps.backoffice.connection.models.SqlConnection`.
"""

import os
from typing import ClassVar, Optional

from pydantic import Field, ValidationInfo, field_validator

from smarter.apps.backoffice.connection.models import SqlConnection as SqlConnectionORM
from smarter.apps.backoffice.connection.tls import is_pem, pem_error
from smarter.apps.core.manifest.models import (
    AbstractSAMOwnedSpecBase,
    SmarterBasePydanticModel,
)
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.manifest.exceptions import SAMValidationError

from .const import (
    MANIFEST_KIND,
)
from .enum import DbEngines, DBMSAuthenticationMethods

filename = os.path.splitext(os.path.basename(__file__))[0]
"""The name of this module, ``spec``."""

MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""
The ``class_identifier`` of the section, ``SqlConnection.spec``.

SAM models use it to name themselves in error messages.
"""


class Connection(SmarterBasePydanticModel):
    """The address of a SQL database, and the login, TLS, proxy and pool settings with which Smarter connects to it."""

    dbEngine: str = Field(
        ...,
        description=f"The database engine. One of: {DbEngines.all()}.",
    )
    hostname: str = Field(
        ...,
        description="The hostname of the database server, e.g. mysql.example.com.",
    )
    port: Optional[int] = Field(
        None,
        description="The port of the database server. Defaults to the usual port of the dbEngine.",
    )
    database: str = Field(..., description="The name of the database, e.g. sales.")
    username: Optional[str] = Field(None, description="The username with which to sign in to the database.")
    password: Optional[str] = Field(
        None, description="The name of the Secret that holds the password for the database."
    )
    timeout: int = Field(
        SqlConnectionORM.DBMS_DEFAULT_TIMEOUT,
        description="The number of seconds to wait for a connection. Defaults to 30.",
    )
    useSsl: bool = Field(
        False,
        description="Whether to encrypt the connection with TLS.",
    )
    sslCert: Optional[str] = Field(
        None,
        description="The client's SSL certificate, if the server requires one: PEM content, beginning with -----BEGIN, never a file path.",
    )
    sslKey: Optional[str] = Field(
        None,
        description="The client certificate's key: PEM content, beginning with -----BEGIN, never a file path.",
    )
    sslCa: Optional[str] = Field(
        None,
        description="The Certificate Authority (CA) certificate that verifies the server: PEM content, beginning with -----BEGIN, never a file path. Without it, the server is verified against the system's CAs.",
    )
    proxyHost: Optional[str] = Field(
        None,
        description="The hostname of the SSH server or proxy through which to reach the database.",
    )
    proxyPort: Optional[int] = Field(
        None,
        description="The port of the SSH server or proxy.",
    )
    proxyUsername: Optional[str] = Field(None, description="The username for the SSH server or proxy.")
    proxyPassword: Optional[str] = Field(
        None, description="The name of the Secret that holds the password for the SSH server or proxy."
    )
    sshKnownHosts: Optional[str] = Field(
        None,
        description="The contents of a known_hosts file, with which the SSH server's identity is verified.",
    )
    poolSize: int = Field(
        5,
        description="The number of connections that are kept open for reuse.",
    )
    maxOverflow: int = Field(
        10,
        description="The number of connections that may be opened in addition to poolSize.",
    )
    authenticationMethod: str = Field(
        DBMSAuthenticationMethods.NONE.value,
        description=f"How to reach the server and sign in to it. One of: {DBMSAuthenticationMethods.all()}.",
    )

    @field_validator("dbEngine")
    def validate_db_engine(cls, v) -> str:
        """
        Validate that ``dbEngine`` is one of the supported Django database backends.

        :param v: The database engine.
        :returns: The database engine, unchanged.
        :raises SAMValidationError: if it is not in ``DbEngines.all()``.
        """
        if v in DbEngines.all():
            return v
        raise SAMValidationError(f"Invalid SQL connection engine: {v}. Must be one of {DbEngines.all()}")

    @field_validator("hostname")
    def validate_host(cls, v) -> str:
        """
        Validate that ``hostname`` is a clean string.

        :param v: The database host.
        :returns: The host, unchanged.
        :raises SAMValidationError: if it is not a clean string.
        """
        if SmarterValidator.is_valid_cleanstring(v):
            return v
        raise SAMValidationError(f"Invalid SQL connection host: {v}. Must be a valid domain, IPv4, or IPv6 address.")

    @field_validator("port")
    def validate_port(cls, v, values) -> Optional[int]:
        """
        Validate that ``port`` is between 1 and 65535.

        If a manifest omits the port, this method isn't called, and
        :class:`~smarter.apps.backoffice.connection.models.SqlConnection` connects to port 3306, whichever the engine.

        :param v: The port, or None.
        :param values: Pydantic's description of the field that is being validated.
        :returns: The port, unchanged.
        :raises SAMValidationError: If the port isn't between 1 and 65535.
        :raises AttributeError: If the manifest sets the port to null, since ``values`` isn't the mapping of fields that
            the code expects.
        """
        if v is None:
            db_engine = values.get("dbEngine")
            default_port = None
            for engine, port in SqlConnectionORM.DBMS_CHOICES:
                if engine == db_engine:
                    default_port = port
                    break
            if default_port is not None:
                return int(default_port)
        if v and (v < 1 or v > 65535):
            raise SAMValidationError(f"Invalid SQL connection port: {v}. Must be between 1 and 65535.")
        return v

    @field_validator("database")
    def validate_database(cls, v) -> str:
        """
        Validate that ``database`` is a clean string.

        :param v: The database name.
        :returns: The database name, unchanged.
        :raises SAMValidationError: if it is not a clean string.
        """
        if SmarterValidator.is_valid_cleanstring(v):
            return v
        raise SAMValidationError(f"Invalid database name: {v}. Must be a valid string.")

    @field_validator("username")
    def validate_username(cls, v) -> Optional[str]:
        """
        Validate that ``username``, when set, is a clean string.

        :param v: The username, or None.
        :returns: The username, unchanged.
        :raises SAMValidationError: if it is not a clean string.
        """
        if v is None:
            return v
        if SmarterValidator.is_valid_cleanstring(v):
            return v
        raise SAMValidationError(f"Invalid username: {v}. Must be a valid string.")

    @field_validator("password")
    def validate_password(cls, v) -> str:
        """
        Accept ``password`` as is: it is the name of a Secret, not the password itself.

        :param v: The name of the Secret that holds the password.
        :returns: The value, unchanged.
        """
        return v

    @field_validator("timeout")
    def validate_timeout(cls, v) -> int:
        """
        Default ``timeout`` when it is missing or 0, and validate that it is positive.

        :param v: The timeout in seconds, or None.
        :returns: The timeout, or ``SqlConnection.DBMS_DEFAULT_TIMEOUT`` when it is falsy.
        :raises SAMValidationError: if the timeout is not greater than 0.
        """
        v = v or SqlConnectionORM.DBMS_DEFAULT_TIMEOUT
        if v > 0:
            return v
        raise SAMValidationError(f"Invalid timeout: {v}. Must be greater than 0.")

    @field_validator("proxyHost")
    def validate_proxy_host(cls, v) -> Optional[str]:
        """
        Validate that ``proxyHost``, when set, is a valid domain.

        :param v: The proxy host, or None.
        :returns: The proxy host, unchanged.
        :raises SAMValidationError: if it is not a valid domain.
        """
        if v is None:
            return v
        if v and not SmarterValidator.is_valid_domain(v):
            raise SAMValidationError(f"Invalid SQL proxy host: {v}. Must be a valid domain, IPv4, or IPv6 address.")
        return v

    @field_validator("proxyPort")
    def validate_proxy_port(cls, v) -> Optional[int]:
        """
        Validate that ``proxyPort``, when set, is between 1 and 65535.

        :param v: The proxy port, or None.
        :returns: The proxy port, unchanged.
        :raises SAMValidationError: if it is out of range.
        """
        if v is None:
            return v
        if v < 1 or v > 65535:
            raise SAMValidationError(f"Invalid SQL proxy port: {v}. Must be between 1 and 65535.")
        return v

    @field_validator("poolSize")
    def validate_pool_size(cls, v) -> Optional[int]:
        """
        Validate that ``poolSize``, when set, is greater than 0.

        :param v: The connection pool size, or None.
        :returns: The pool size, unchanged.
        :raises SAMValidationError: if it is not greater than 0.
        """
        if v is None:
            return v
        if v > 0:
            return v
        raise SAMValidationError(f"Invalid pool size: {v}. Must be greater than 0.")

    @field_validator("maxOverflow")
    def validate_max_overflow(cls, v) -> Optional[int]:
        """
        Validate that ``maxOverflow``, when set, is 0 or greater.

        :param v: The maximum pool overflow, or None.
        :returns: The maximum overflow, unchanged.
        :raises SAMValidationError: if it is negative.
        """
        if v is None:
            return v
        if v >= 0:
            return v
        raise SAMValidationError(f"Invalid max overflow: {v}. Must be 0 or greater.")

    @field_validator("authenticationMethod")
    def validate_authentication_method(cls, v) -> str:
        """
        Validate that ``authenticationMethod`` is one of the supported authentication methods.

        :param v: The authentication method.
        :returns: The authentication method, unchanged.
        :raises SAMValidationError: if it is not in ``DBMSAuthenticationMethods.all()``.
        """
        if v in DBMSAuthenticationMethods.all():
            return v
        raise SAMValidationError(
            f"Invalid authentication method: {v}. Must be one of {DBMSAuthenticationMethods.all()}"
        )

    @field_validator("useSsl")
    def validate_use_ssl(cls, v) -> bool:
        """
        Validate that ``useSsl`` is a boolean.

        :param v: Whether to use SSL.
        :returns: The value, unchanged.
        :raises SAMValidationError: if it is not a boolean.
        """
        if isinstance(v, bool):
            return v
        raise SAMValidationError(f"Invalid useSsl value: {v}. Must be a boolean.")

    @field_validator("sslCert", "sslKey", "sslCa")
    def validate_ssl_fields(cls, v, info: ValidationInfo) -> Optional[str]:
        """
        Validate that ``sslCert``, ``sslKey`` and ``sslCa`` are PEM content.

        The platform never opens a file that a manifest names (#1195): see :mod:`smarter.apps.backoffice.connection.tls`.

        :param v: The SSL certificate, key or CA, or None.
        :param info: The field being validated.
        :returns: The value, unchanged.
        :raises SAMValidationError: If it isn't PEM content, e.g. a file path.
        """
        if is_pem(v):
            return v
        raise SAMValidationError(pem_error(str(info.field_name)))

    @field_validator("sshKnownHosts")
    def validate_ssh_known_hosts(cls, v) -> Optional[str]:
        """
        Accept ``sshKnownHosts`` as is.

        :param v: The SSH known hosts, or None.
        :returns: The value, unchanged.
        """
        return v


class SAMSqlConnectionSpec(AbstractSAMOwnedSpecBase):
    """The ``spec`` of a SqlConnection manifest, which holds the ``connection`` settings."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    connection: Connection = Field(
        ...,
        description=(
            "The address of the database, and the login, TLS, proxy and pool settings with which to connect to " "it."
        ),
    )
