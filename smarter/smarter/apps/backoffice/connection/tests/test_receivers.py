"""Test :mod:`smarter.apps.backoffice.connection.receivers`, for the failures that the SqlConnection model reports."""

import logging
from unittest.mock import MagicMock

from smarter.apps.backoffice.connection import receivers
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.log_capture import WrappedLoggerCapture


class TestSqlConnectionFailedReceiver(SmarterTestBase):
    """Test that a failed connection is logged once, at ERROR, with what failed."""

    def test_the_stage_is_logged(self):
        capture = WrappedLoggerCapture(self, receivers.logger)
        connection = MagicMock()
        connection.get_connection_string.return_value = "mysql://user:****@db:3306/test"
        receivers.handle_sql_connection_failed(
            sender=None, connection=connection, stage="SSH connection", error="host unreachable"
        )
        error = capture.text(logging.ERROR)
        self.assertIn("SSH connection failed: host unreachable", error)
        self.assertIn("****", error)

    def test_the_stage_defaults_to_connection(self):
        capture = WrappedLoggerCapture(self, receivers.logger)
        receivers.handle_sql_connection_failed(sender=None, connection=MagicMock(), error="refused")
        self.assertIn("connection failed: refused", capture.text(logging.ERROR))


class TestSqlConnectionQueryReceivers(SmarterTestBase):
    """Test that a query is logged without its SQL, which can hold what a person typed."""

    def test_the_sql_is_not_logged(self):
        capture = WrappedLoggerCapture(self, receivers.logger)
        connection = MagicMock()
        connection.get_connection_string.return_value = "mysql://user:****@db:3306/test"
        sql = "SELECT * FROM people WHERE name = 'Jane';"
        receivers.handle_sql_connection_query_attempted(sender=None, connection=connection, sql=sql, limit=10)
        receivers.handle_sql_connection_query_success(sender=None, connection=connection, sql=sql, limit=10)
        receivers.handle_sql_connection_query_failed(
            sender=None, connection=connection, sql=sql, limit=10, error="Unknown column 'Jane' in 'where clause'"
        )
        self.assertEqual(capture.text().count("limit: 10"), 3)
        self.assertIn("Unknown column '...'", capture.text(logging.ERROR))
        self.assertNotIn("Jane", capture.text())
        self.assertNotIn("SELECT", capture.text())

    def test_an_api_error_names_only_the_host(self):
        capture = WrappedLoggerCapture(self, receivers.logger)
        receivers.handle_api_connection_query_failed(
            sender=None, connection=MagicMock(), status_code=500, error="https://example.com/people/jane failed"
        )
        self.assertIn("HTTP 500 - error: https://example.com/... failed", capture.text())
