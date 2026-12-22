"""
Test :mod:`smarter.apps.backoffice.mcpclient.tasks`.

The Celery tasks are called directly, which runs them synchronously, in this process.

.. note::

    **Experimental.** The MCPClient was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

import logging
from unittest import mock

from smarter.apps.backoffice.mcpclient import receivers
from smarter.apps.backoffice.mcpclient.connection import MCPServerConnection
from smarter.apps.backoffice.mcpclient.exceptions import (
    SmarterMCPClientConfigurationError,
    SmarterMCPClientConnectionError,
)
from smarter.apps.backoffice.mcpclient.models import MCPClient, MCPConnectionStatus
from smarter.apps.backoffice.mcpclient.tasks import refresh
from smarter.apps.backoffice.mcpclient.tasks.refresh import (
    refresh_mcpclient,
    refresh_mcpclients,
)
from smarter.lib.unittest.log_capture import WrappedLoggerCapture

from .base_classes import TEST_SERVER_NAME, MCPClientTestBase, mock_mcp_server


class TestMCPClientTasks(MCPClientTestBase):
    """Test refresh_mcpclient() and refresh_mcpclients()."""

    def test_refresh_mcpclient(self):
        """Test that refresh_mcpclient() connects, and records the connection."""
        with mock_mcp_server():
            status = refresh_mcpclient(self.mcpclient.pk)
        self.assertEqual(status, MCPConnectionStatus.CONNECTED)
        mcpclient = MCPClient.objects.get(pk=self.mcpclient.pk)
        self.assertEqual(mcpclient.server_name, TEST_SERVER_NAME)
        self.assertEqual(sorted(mcpclient.tools), ["add_numbers", "echo", "fail"])

    def test_refresh_mcpclient_bypasses_the_cache(self):
        """Test that refresh_mcpclient() reconnects even if the catalog is cached."""
        with mock_mcp_server() as guard:
            refresh_mcpclient(self.mcpclient.pk)
            refresh_mcpclient(self.mcpclient.pk)
        self.assertEqual(guard.call_count, 2)

    def test_refresh_mcpclient_failure(self):
        """Test that an unreachable server is recorded, and does not fail the task."""
        with mock.patch.object(
            MCPServerConnection, "discover", side_effect=SmarterMCPClientConnectionError("server is down")
        ):
            status = refresh_mcpclient(self.mcpclient.pk)
        self.assertEqual(status, MCPConnectionStatus.ERROR)
        self.assertIn("server is down", MCPClient.objects.get(pk=self.mcpclient.pk).last_error)

    def test_refresh_mcpclient_failure_warns_once(self):
        """
        Test that a server that stays unreachable warns once, when it begins failing, and is INFO afterwards,.

        logged by the receiver alone (issue #1211).
        """
        MCPClient.objects.filter(pk=self.mcpclient.pk).update(status=MCPConnectionStatus.CONNECTED)
        capture = WrappedLoggerCapture(self, refresh.logger, receivers.logger)
        with mock.patch.object(
            MCPServerConnection, "discover", side_effect=SmarterMCPClientConnectionError("server is down")
        ):
            refresh_mcpclient(self.mcpclient.pk)
            refresh_mcpclient(self.mcpclient.pk)
        warnings = capture.messages(logging.WARNING)
        self.assertEqual(len(warnings), 1, warnings)
        self.assertIn("handle_mcpclient_connection_failed()", warnings[0])
        self.assertIn("server is down", capture.text(logging.INFO))

    def test_refresh_mcpclient_configuration_error_warns(self):
        """Test that an error other than a connection's, which sends no signal, is still a warning."""
        capture = WrappedLoggerCapture(self, refresh.logger)
        with mock.patch.object(
            refresh, "get_cached_catalog", side_effect=SmarterMCPClientConfigurationError("no endpoint")
        ):
            refresh_mcpclient(self.mcpclient.pk)
        self.assertIn("no endpoint", capture.text(logging.WARNING))

    def test_refresh_mcpclient_missing(self):
        """Test that refresh_mcpclient() does nothing for an MCPClient that does not exist."""
        self.assertIsNone(refresh_mcpclient(999999999))

    def test_refresh_mcpclients(self):
        """Test that refresh_mcpclients() queues a refresh of every active MCPClient."""
        inactive = self.new_mcpclient("test_mcpclient_tasks_inactive", is_active=False)
        task = self.mcpclient_tasks["refresh_mcpclient"]
        count = refresh_mcpclients()
        queued = [call.args[0] for call in task.delay.call_args_list]
        self.assertEqual(count, len(queued))
        self.assertIn(self.mcpclient.pk, queued)
        self.assertNotIn(inactive.pk, queued)
