"""
TLS for a SqlConnection: its ``sslCa``, ``sslCert`` and ``sslKey`` are PEM content, never file paths.

A manifest holds the certificates themselves, as their fields say. They were once passed to the database driver as
they were, and PyMySQL opens its ``ca``, ``cert`` and ``key`` options as files, so a manifest could make the platform
open any path of its own filesystem, and its error said whether the path existed (issue #1195). Now:

- :func:`is_pem` is the rule that the manifest and the model enforce: a value is a PEM block, or nothing.
- :func:`driver_options` turns the connection's options, which keep the PEM content so that a tool call can carry
  them to the tool worker as JSON, into the driver's, just before it connects. For MySQL, that is an
  :class:`ssl.SSLContext`, which PyMySQL accepts in place of its ``ssl`` dict: the CA is loaded from memory, and the
  client certificate and key are written to a private temporary directory only while the context reads them.

Other engines' drivers don't read a Django ``ssl`` option, so their options are passed on unchanged.
"""

import os
import ssl
import tempfile
from typing import Optional

from smarter.common.exceptions import SmarterValueError
from smarter.lib.typing import SmarterDictType

from .manifest.models.sql_connection.enum import (
    DbEngines,
)

PEM_PREFIX = "-----BEGIN "
"""How a PEM block starts, e.g. ``-----BEGIN CERTIFICATE-----``."""

SSL_OPTION = "ssl"
"""The key of the TLS settings in a connection's options."""

PRIVATE_FILE_MODE = 0o600
"""The mode of the temporary certificate and key files: readable by the platform's own user only."""


class SqlConnectionTlsError(SmarterValueError):
    """A SqlConnection's TLS certificate, key or CA is not valid, or doesn't belong together."""


def is_pem(value: Optional[str]) -> bool:
    """
    Return whether a certificate, key or CA is PEM content, or empty.

    .. code-block:: python

        is_pem("-----BEGIN CERTIFICATE-----...")  # True
        is_pem(None)  # True
        is_pem("/etc/ssl/ca.pem")  # False

    :param value: The field's value.
    :returns: True for None, an empty string, or a value that starts with a PEM block. False for anything else, e.g. a
        file path.
    """
    if value is None:
        return True
    text = value.strip()
    if not text:
        return True
    return text.startswith(PEM_PREFIX)


def pem_error(field: str) -> str:
    """
    Return the error message for a field whose value isn't PEM content.

    :param field: The field's name, as the manifest spells it, e.g. ``sslCert``.
    :returns: The message.
    """
    return f"{field} must be PEM content, beginning with '{PEM_PREFIX}', not a file path."


def write_private_file(folder: str, name: str, content: str) -> str:
    """
    Write a file that only the platform's own user can read.

    :param folder: The folder.
    :param name: The file's name.
    :param content: Its content.
    :returns: Its path.
    """
    path = os.path.join(folder, name)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, PRIVATE_FILE_MODE)
    with os.fdopen(descriptor, "w", encoding="utf-8") as f:
        f.write(content)
    return path


def _has_content(value: Optional[str]) -> bool:
    """
    Return whether a TLS setting contains anything but whitespace.

    :param value: The setting, or None.
    :returns: True if it contains anything else.
    """
    if value is None:
        return False
    return bool(value.strip())


def _verifying_context(ca: Optional[str]) -> ssl.SSLContext:
    """
    Return a TLS context that verifies the server against ``ca``, or against the system's CAs if there is none.

    :param ca: The CA certificate, PEM, or None.
    :returns: The context.
    :raises SqlConnectionTlsError: If ``ca`` isn't a valid PEM certificate.
    """
    try:
        if _has_content(ca):
            return ssl.create_default_context(cadata=ca)
        return ssl.create_default_context()
    except (ssl.SSLError, ValueError) as e:
        raise SqlConnectionTlsError("sslCa is not a valid PEM certificate.") from e


def _load_client_certificate(context: ssl.SSLContext, cert: str, key: Optional[str]) -> None:
    """
    Load a client certificate and its key into a TLS context.

    Python's :mod:`ssl` can load them only from files. They are written to a private temporary directory, which is
    removed as soon as they have been read.

    :param context: The context to load them into.
    :param cert: The client certificate, PEM.
    :param key: The client certificate's key, PEM, or None if it is in ``cert``.
    :raises SqlConnectionTlsError: If they aren't a valid certificate and its key.
    """
    with tempfile.TemporaryDirectory(prefix="smarter-sql-tls-") as folder:
        certfile = write_private_file(folder, "cert.pem", cert)
        keyfile = None
        if key is not None and _has_content(key):
            keyfile = write_private_file(folder, "key.pem", key)
        try:
            context.load_cert_chain(certfile, keyfile=keyfile)
        except (ssl.SSLError, ValueError) as e:
            raise SqlConnectionTlsError("sslCert and sslKey are not a valid PEM certificate and its key.") from e


def ssl_context(ca: Optional[str], cert: Optional[str], key: Optional[str]) -> ssl.SSLContext:
    """
    Build a client's TLS context from PEM content.

    The server's certificate is verified against ``ca``, else against the system's CAs. A client certificate is
    loaded with its key, from files in a private temporary directory, which is removed as soon as they are read.

    :param ca: The CA certificate, PEM, or None.
    :param cert: The client certificate, PEM, or None.
    :param key: The client certificate's key, PEM, or None (when it is in ``cert``).
    :returns: The context.
    :raises SqlConnectionTlsError: If a value isn't PEM content, or the certificates or key aren't valid. The message
        never includes the operating system's or OpenSSL's text.
    """
    for field, value in (("sslCa", ca), ("sslCert", cert), ("sslKey", key)):
        if not is_pem(value):
            raise SqlConnectionTlsError(pem_error(field))
    context = _verifying_context(ca)
    if cert is None or not _has_content(cert):
        if _has_content(key):
            raise SqlConnectionTlsError("sslKey needs its certificate, sslCert.")
        return context
    _load_client_certificate(context, cert, key)
    return context


def driver_options(engine: Optional[str], options: SmarterDictType) -> SmarterDictType:
    """
    Return a connection's options in the form that its database driver reads.

    Only the TLS settings of MySQL are converted. The options of other engines are returned as they are.

    :param engine: The Django database backend, e.g. ``django.db.backends.mysql``.
    :param options: The connection's options, whose ``ssl``, if any, holds PEM content: ``ca``, ``cert`` and ``key``.
    :returns: A copy of the options. For MySQL, ``ssl`` is an :class:`ssl.SSLContext`.
    :raises SqlConnectionTlsError: If the TLS settings aren't valid PEM content.
    """
    retval: SmarterDictType = dict(options)
    settings = retval.get(SSL_OPTION)
    if engine != DbEngines.MYSQL.value or not isinstance(settings, dict):
        return retval
    retval[SSL_OPTION] = ssl_context(settings.get("ca"), settings.get("cert"), settings.get("key"))
    return retval


__all__ = [
    "PEM_PREFIX",
    "SSL_OPTION",
    "SqlConnectionTlsError",
    "driver_options",
    "is_pem",
    "pem_error",
    "ssl_context",
]
