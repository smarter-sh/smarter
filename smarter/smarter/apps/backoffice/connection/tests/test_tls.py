"""Test :mod:`smarter.apps.backoffice.connection.tls`: a SqlConnection's certificates are PEM content, never file paths (#1195)."""

import datetime
import os
import ssl
import stat
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from smarter.apps.backoffice.connection import tls
from smarter.apps.backoffice.connection.execution import SqlToolCall, query_database
from smarter.apps.backoffice.connection.manifest.models.sql_connection.enum import (
    DbEngines,
)
from smarter.apps.backoffice.connection.manifest.models.sql_connection.spec import (
    Connection,
)
from smarter.apps.backoffice.connection.tests.test_sql_connection_model import (
    sqlite_connection,
)
from smarter.apps.backoffice.connection.tls import (
    SqlConnectionTlsError,
    driver_options,
    is_pem,
    ssl_context,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.unittest.base_classes import SmarterTestBase

A_PATH = "/etc/hosts"
"""A file that exists on every platform's pod: it must never be opened as a certificate."""


def self_signed_certificate() -> tuple[str, str]:
    """A self-signed certificate and its key, PEM."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test.example.com")])
    now = datetime.datetime.now(datetime.timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    certificate_pem = certificate.public_bytes(serialization.Encoding.PEM).decode()
    key_pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    return certificate_pem, key_pem


class TestTls(SmarterTestBase):
    """A SqlConnection's TLS certificates are PEM content, which reaches the driver without a path from a manifest."""

    certificate: str
    key: str

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.certificate, cls.key = self_signed_certificate()

    def test_is_pem(self):
        """Empty, or a PEM block; never a path."""
        for value in (None, "", "  \n", self.certificate, f"\n{self.key}"):
            self.assertTrue(is_pem(value), repr(value))
        for value in (A_PATH, "cert.pem", "~/.ssh/id_rsa", "BEGIN CERTIFICATE"):
            self.assertFalse(is_pem(value), value)

    def test_a_ca_from_memory(self):
        """The CA is loaded from its content, and the server is verified against it."""
        context = ssl_context(self.certificate, None, None)
        self.assertIsInstance(context, ssl.SSLContext)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertEqual(len(context.get_ca_certs()), 1)

    def test_a_client_certificate_in_private_files_that_are_removed(self):
        """The client certificate and key are written, readable by the platform only, then removed."""
        written: list[str] = []
        real_write = tls.write_private_file

        def write(folder, name, content):
            path = real_write(folder, name, content)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            written.append(path)
            return path

        with patch.object(tls, "write_private_file", side_effect=write):
            context = ssl_context(None, self.certificate, self.key)
        self.assertIsInstance(context, ssl.SSLContext)
        self.assertEqual(len(written), 2)
        for path in written:
            self.assertFalse(os.path.exists(path))
        self.assertFalse(os.path.exists(os.path.dirname(written[0])))

    def test_a_path_is_never_opened(self):
        """A path is refused before anything is read, and the error doesn't say whether it exists."""
        for ca, cert, key in ((A_PATH, None, None), (None, A_PATH, None), (None, self.certificate, A_PATH)):
            with self.subTest(ca=ca, cert=cert, key=key):
                with patch("builtins.open") as opened:
                    with self.assertRaises(SqlConnectionTlsError) as raised:
                        ssl_context(ca, cert, key)
                opened.assert_not_called()
                self.assertIn("must be PEM content", str(raised.exception))
                self.assertNotIn("Errno", str(raised.exception))

    def test_invalid_pem(self):
        """Content that is not a valid certificate, or a certificate without its key, is refused without OpenSSL's text."""
        broken = "-----BEGIN CERTIFICATE-----\nbm90IGEgY2VydGlmaWNhdGU=\n-----END CERTIFICATE-----\n"
        with self.assertRaisesRegex(SqlConnectionTlsError, "sslCa is not a valid PEM certificate.$"):
            ssl_context(broken, None, None)
        with self.assertRaisesRegex(SqlConnectionTlsError, "sslCert and sslKey are not a valid"):
            ssl_context(None, broken, self.key)
        with self.assertRaisesRegex(SqlConnectionTlsError, "needs its certificate"):
            ssl_context(None, None, self.key)
        self.assertTrue(issubclass(SqlConnectionTlsError, SmarterValueError))

    def test_driver_options(self):
        """MySQL's ssl option becomes a context; other engines' options, and the input, are left as they are."""
        options = {"connect_timeout": 5, "ssl": {"ca": self.certificate, "cert": None, "key": None}}
        mysql = driver_options(DbEngines.MYSQL.value, options)
        self.assertIsInstance(mysql["ssl"], ssl.SSLContext)
        self.assertEqual(mysql["connect_timeout"], 5)
        self.assertIsInstance(options["ssl"], dict)
        self.assertEqual(driver_options(DbEngines.POSTGRES.value, options), options)
        self.assertEqual(driver_options(DbEngines.MYSQL.value, {"connect_timeout": 5}), {"connect_timeout": 5})

    def test_the_model_refuses_a_path(self):
        """Saving a SqlConnection with a path validates it first, and refuses it, before connecting."""
        connection = sqlite_connection(use_ssl=True, ssl_cert=A_PATH)
        with patch.object(type(connection), "test_connection") as test_connection:
            with self.assertRaisesRegex(SmarterValueError, "sslCert must be PEM content"):
                connection.validate()
        test_connection.assert_not_called()

    def test_the_manifest_refuses_a_path(self):
        """A manifest whose sslCa, sslCert or sslKey is a path is not valid."""
        fields = {
            "dbEngine": DbEngines.MYSQL.value,
            "hostname": "db.example.com",
            "port": 3306,
            "username": "user",
            "database": "db",
            "authenticationMethod": "tcpip",
            "useSsl": True,
        }
        for field in ("sslCa", "sslCert", "sslKey"):
            with self.subTest(field=field):
                with self.assertRaisesRegex(SAMValidationError, f"{field} must be PEM content"):
                    Connection.model_validate({**fields, field: A_PATH})
        connection = Connection.model_validate({**fields, "sslCa": self.certificate})
        self.assertEqual(connection.sslCa, self.certificate)

    def test_a_tool_call_with_a_path_fails_cleanly(self):
        """The tool worker refuses a path too, as a failure to connect, without reaching the database."""
        call = SqlToolCall(
            engine=DbEngines.MYSQL.value,
            database="db",
            host="db.example.com",
            port=3306,
            sql="select 1",
            options={"ssl": {"ca": A_PATH, "cert": None, "key": None}},
        )
        with patch("smarter.apps.backoffice.connection.execution.ConnectionHandler") as handler:
            result = query_database(call, call.host, call.port)
        handler.assert_not_called()
        self.assertIsNotNone(result.failure)
        self.assertIn("sslCa must be PEM content", str(result.failure))
