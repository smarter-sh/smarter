"""Test the methods of :class:`smarter.apps.backoffice.connection.models.SqlConnection` that connect to a database and query it, with an in-memory SQLite database, so that no database server is needed."""

from typing import cast
from unittest.mock import MagicMock, patch

import requests

from smarter.apps.backoffice.connection.manifest.models.sql_connection.enum import (
    DbEngines,
    DBMSAuthenticationMethods,
)
from smarter.apps.backoffice.connection.models import ConnectionBase, SqlConnection
from smarter.apps.backoffice.connection.ssh import SshTunnelError
from smarter.apps.backoffice.llmtool.runner import ToolCallResult
from smarter.apps.core.secret.models import Secret
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json
from smarter.lib.unittest.base_classes import SmarterTestBase

MODULE = "smarter.apps.backoffice.connection.models.sql_connection"


def sqlite_connection(**kwargs) -> SqlConnection:
    """An unsaved SqlConnection to an in-memory SQLite database."""
    fields = {
        "name": "test_sqlite_connection",
        "db_engine": DbEngines.SQLITE.value,
        "database": ":memory:",
        "hostname": "localhost",
        "port": 0,
        "username": "test_user",
        "authentication_method": DBMSAuthenticationMethods.NONE.value,
        "timeout": 5,
    }
    fields.update(kwargs)
    return SqlConnection(**fields)


class TestSqlConnectionModel(SmarterTestBase):
    """Test connecting, querying, and the connection's settings and strings."""

    def test_connect_and_query(self):
        """Test that the connection is established, queried, and closed, with and without a limit."""
        connection = sqlite_connection()
        self.assertTrue(connection.test_connection())
        self.assertTrue(connection.validate())
        result = connection.execute_query("SELECT 1 AS one UNION SELECT 2 AS one;")
        assert isinstance(result, str)
        rows = json.loads(result)
        self.assertEqual([row["one"] for row in rows], [1, 2])
        result = connection.execute_query("SELECT 1 AS one UNION SELECT 2 AS one;", limit=1)
        assert isinstance(result, str)
        rows = json.loads(result)
        self.assertEqual(len(rows), 1)
        connection.close()
        connection.close()

    def test_context_manager_closes_the_connection(self):
        """Test that the ``with`` statement closes the connection on exit, also when the block raises."""
        with sqlite_connection() as connection:
            self.assertIsNotNone(connection.connection)
        self.assertIsNone(connection._connection)
        with self.assertRaises(RuntimeError):
            with sqlite_connection() as connection:
                self.assertIsNotNone(connection.connection)
                raise RuntimeError("boom")
        self.assertIsNone(connection._connection)

    def test_test_connection_uses_the_tool_runner(self):
        """Test that test_connection() connects where the tool calls run, never from the app's own process."""
        connection = sqlite_connection()
        with (
            patch(f"{MODULE}.get_tool_runner") as get_tool_runner,
            patch.object(SqlConnection, "get_connection") as get_connection,
        ):
            run = get_tool_runner.return_value.run
            run.return_value = ToolCallResult(value="[]")
            self.assertTrue(connection.validate())
            self.assertEqual(run.call_args.args[0].sql, SqlConnection.TEST_QUERY)
            run.return_value = ToolCallResult(value="syntax error", is_error=True)
            self.assertTrue(connection.test_connection(), "a database that refuses the query was reached")
            run.return_value = ToolCallResult(failure="could not connect to the database: refused")
            self.assertFalse(connection.validate())
            self.assertFalse(connection.connected)
        get_connection.assert_not_called()

    def test_test_connection_without_an_ssh_server(self):
        """Test that a connection that can't be resolved into a call is reported as not connected."""
        connection = sqlite_connection(authentication_method=DBMSAuthenticationMethods.TCPIP_SSH.value)
        self.assertFalse(connection.test_connection())

    def test_tcpip(self):
        connection = sqlite_connection(authentication_method=DBMSAuthenticationMethods.TCPIP.value)
        self.assertTrue(connection.test_connection())

    def test_unknown_authentication_method(self):
        with self.assertRaises(SmarterValueError):
            sqlite_connection(authentication_method="kerberos").get_connection()

    def test_connection_and_query_failures(self):
        """Test that a connection that fails returns None, and a query that fails returns False, as documented."""
        self.assertIsNone(sqlite_connection(db_engine="django.db.backends.no_such_engine").get_connection())
        self.assertFalse(sqlite_connection().execute_query("SELECT * FROM no_such_table"))

    def test_failure_log_masks_password(self):
        """Test that a failed connection is logged with its password masked."""
        password = MagicMock(spec=Secret)
        password.get_secret.return_value = "s3cret"
        connection = sqlite_connection(db_engine="django.db.backends.no_such_engine")
        with (
            patch.object(SqlConnection, "password", password, create=True),
            patch("smarter.apps.backoffice.connection.receivers.logger") as logger,
        ):
            self.assertIsNone(connection.get_connection())
        logged = str(logger.error.call_args_list)
        self.assertIn("******", logged)
        self.assertNotIn("s3cret", logged)

    def assert_default_database(self, authentication_method: str, **fields):
        """Assert that the connection's Django settings are given to ConnectionHandler as its default database."""
        connection = sqlite_connection(authentication_method=authentication_method, **fields)
        with (
            patch("smarter.apps.backoffice.connection.models.sql_connection.ConnectionHandler") as handler,
            patch("smarter.apps.backoffice.connection.models.sql_connection.SshTunnel"),
        ):
            try:
                connection.get_connection()
            except Exception:  # pylint: disable=broad-except
                pass
        databases = handler.call_args.args[0]
        self.assertIn("default", databases)
        self.assertEqual(databases["default"]["ENGINE"], DbEngines.SQLITE.value)

    def test_tcpip_default_database(self):
        self.assert_default_database(DBMSAuthenticationMethods.TCPIP.value)

    def test_ldap_default_database(self):
        self.assert_default_database(DBMSAuthenticationMethods.LDAP_USER_PWD.value)

    def test_tcpip_ssh_default_database(self):
        self.assert_default_database(DBMSAuthenticationMethods.TCPIP_SSH.value, proxy_host="bastion.example.com")

    def test_ldap_options(self):
        connection = sqlite_connection(authentication_method=DBMSAuthenticationMethods.LDAP_USER_PWD.value)
        self.assertEqual(connection.db_options, {"authentication": "LDAP"})

    def test_mysql_timeouts(self):
        """Test that a MySQL connection's timeout is the driver's connect, read and write timeouts."""
        connection = sqlite_connection(db_engine=DbEngines.MYSQL.value, timeout=12)
        options = connection.django_db_connection["OPTIONS"]
        self.assertEqual(options["connect_timeout"], 12)
        self.assertEqual(options["read_timeout"], 12)
        self.assertEqual(options["write_timeout"], 12)

    def test_postgres_timeouts(self):
        """Test that a PostgreSQL connection's timeout is its connect timeout and statement timeout."""
        connection = sqlite_connection(db_engine=DbEngines.POSTGRES.value, timeout=7)
        self.assertEqual(connection.db_options, {"connect_timeout": 7, "options": "-c statement_timeout=7000"})

    def test_default_timeout(self):
        """Test that a connection without a timeout gets the default one."""
        connection = sqlite_connection(db_engine=DbEngines.MYSQL.value, timeout=None)
        self.assertEqual(connection.db_options["read_timeout"], SqlConnection.DBMS_DEFAULT_TIMEOUT)

    def test_settings_and_strings(self):
        connection = sqlite_connection(use_ssl=True, ssl_ca="ca", ssl_cert="cert", ssl_key="key")
        self.assertEqual(connection.db_options["ssl"], {"ca": "ca", "cert": "cert", "key": "key"})
        settings = connection.django_db_connection
        self.assertEqual(settings["ENGINE"], DbEngines.SQLITE.value)
        self.assertIsNone(settings["PASSWORD"])
        self.assertIn("test_user:******@localhost", connection.connection_string)
        self.assertNotIn("******", connection.get_connection_string(masked=False))
        self.assertIn("test_sqlite_connection", str(connection))

    def test_password(self):
        """Test that the password is masked, and given to Django unmasked."""
        password = MagicMock(spec=Secret)
        password.get_secret.return_value = "s3cret"
        connection = sqlite_connection()
        with patch.object(SqlConnection, "password", password, create=True):
            self.assertIn(":******@", connection.get_connection_string())
            self.assertIn(":s3cret@", connection.get_connection_string(masked=False))
            self.assertEqual(connection.django_db_connection["PASSWORD"], "s3cret")

    def test_proxy(self):
        connection = sqlite_connection(proxy_protocol="http", proxy_host="proxy.example.com", proxy_port=8080)
        with patch(
            "smarter.apps.backoffice.connection.models.sql_connection.requests.get",
            return_value=MagicMock(status_code=200),
        ) as get:
            self.assertTrue(connection.test_proxy())
        self.assertIn("http", get.call_args.kwargs["proxies"])
        with patch(
            "smarter.apps.backoffice.connection.models.sql_connection.requests.get",
            side_effect=requests.ConnectionError("down"),
        ):
            self.assertFalse(connection.test_proxy())

    def test_proxy_password(self):
        """Test that the proxy url has the proxy password's value, rather than the Secret."""
        password = MagicMock(spec=Secret)
        password.get_secret.return_value = "proxy-s3cret"
        cast(MagicMock, password.__str__).return_value = "<Secret proxy_password>"
        connection = sqlite_connection(proxy_protocol="http", proxy_host="proxy.example.com", proxy_username="u")
        with (
            patch.object(SqlConnection, "proxy_password", password, create=True),
            patch(
                "smarter.apps.backoffice.connection.models.sql_connection.requests.get",
                return_value=MagicMock(status_code=200),
            ) as get,
        ):
            connection.test_proxy()
        self.assertIn("u:proxy-s3cret@", get.call_args.kwargs["proxies"]["http"])


class TestSqlConnectionModelFailures(SmarterTestBase):
    """Test the connection methods' failure handling, with the database and SSH clients mocked."""

    def test_tcpip_unusable_connection(self):
        """A connection that isn't usable after connecting is None."""
        with patch(f"{MODULE}.ConnectionHandler") as handler:
            handler.return_value.__getitem__.return_value.is_usable.return_value = False
            self.assertIsNone(sqlite_connection().connect_tcpip())

    def test_tcpip_ssh(self):
        """
        An SSH tunnelled connection opens a tunnel from the proxy fields, and connects the driver to its local port.

        The tunnel closes with the connection. A tunnel that can't be opened, or a connection without an SSH
        server, is None.
        """
        connection = sqlite_connection(
            authentication_method=DBMSAuthenticationMethods.TCPIP_SSH.value,
            ssh_known_hosts="bastion.example.com ssh-ed25519 AAAA",
            proxy_host="bastion.example.com",
            proxy_port=2222,
            proxy_username="tunnel",
        )
        with patch(f"{MODULE}.SshTunnel") as tunnel_class, patch(f"{MODULE}.ConnectionHandler") as handler:
            tunnel = tunnel_class.return_value
            tunnel.local_port = 40123
            db_wrapper = handler.return_value.__getitem__.return_value
            self.assertIs(connection.connect_tcpip_ssh(), db_wrapper)
            kwargs = tunnel_class.call_args.kwargs
            self.assertEqual(kwargs["ssh_host"], "bastion.example.com")
            self.assertEqual(kwargs["ssh_port"], 2222)
            self.assertEqual(kwargs["username"], "tunnel")
            self.assertEqual(kwargs["known_hosts"], "bastion.example.com ssh-ed25519 AAAA")
            settings = handler.call_args.args[0]["default"]
            self.assertEqual((settings["HOST"], settings["PORT"]), ("127.0.0.1", "40123"))
            connection._connection = db_wrapper  # pylint: disable=protected-access
            connection.close()
            tunnel.close.assert_called_once()

            tunnel.open.side_effect = SshTunnelError("refused")
            self.assertIsNone(connection.connect_tcpip_ssh())

        connection.proxy_host = None
        self.assertIsNone(connection.connect_tcpip_ssh())

    def test_default_port_of_each_engine(self):
        """A connection without a port uses the usual port of its engine, everywhere that a port is used."""
        usual_ports = {
            DbEngines.POSTGRES.value: 5432,
            DbEngines.MYSQL.value: 3306,
            DbEngines.ORACLE.value: 1521,
            DbEngines.MSSQL.value: 1433,
            DbEngines.SYBASE.value: 5000,
        }
        for engine, port in usual_ports.items():
            with self.subTest(engine=engine):
                connection = sqlite_connection(db_engine=engine, port=None)
                self.assertEqual(connection.database_port, port)
                self.assertEqual(connection.tool_call("SELECT 1").port, port)
                self.assertEqual(connection.django_db_connection["PORT"], str(port))
                self.assertIn(f"@localhost:{port}/", connection.get_connection_string())

    def test_default_port_through_an_ssh_tunnel(self):
        """The SSH tunnel forwards to the usual port of the engine when the connection has none."""
        connection = sqlite_connection(
            db_engine=DbEngines.POSTGRES.value,
            port=None,
            authentication_method=DBMSAuthenticationMethods.TCPIP_SSH.value,
            proxy_host="bastion.example.com",
        )
        with patch(f"{MODULE}.SshTunnel") as tunnel_class, patch(f"{MODULE}.ConnectionHandler"):
            tunnel_class.return_value.local_port = 40123
            connection.connect_tcpip_ssh()
        self.assertEqual(tunnel_class.call_args.kwargs["remote_port"], 5432)

    def test_a_port_that_is_set_is_used(self):
        """The default never replaces a port that the connection sets."""
        connection = sqlite_connection(db_engine=DbEngines.POSTGRES.value, port=6543)
        self.assertEqual(connection.database_port, 6543)
        self.assertEqual(connection.tool_call("SELECT 1").port, 6543)

    def test_ldap_failure(self):
        with patch(f"{MODULE}.ConnectionHandler", side_effect=RuntimeError("no ldap")):
            self.assertIsNone(sqlite_connection().connect_ldap_user_pwd())

    def test_close_failure(self):
        """A failure to close the connection is logged, and the connection is forgotten."""
        connection = sqlite_connection()
        connection._connection = MagicMock()
        connection._connection.close.side_effect = RuntimeError("already closed")
        connection.close()
        self.assertIsNone(connection._connection)

    def test_save_converts_name_to_snake_case(self):
        connection = sqlite_connection(name="Not Snake Case")
        with patch.object(ConnectionBase, "save") as save:
            connection.save()
        save.assert_called_once()
        self.assertEqual(connection.name, "not_snake_case")
