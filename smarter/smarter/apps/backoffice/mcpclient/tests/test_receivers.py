"""
Test :mod:`smarter.apps.backoffice.mcpclient.receivers`.

.. note::

    **Experimental.** The MCPClient was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

import logging
from unittest import mock

from smarter.apps.backoffice.mcpclient import receivers
from smarter.apps.backoffice.mcpclient.connection import MCPServerCatalog
from smarter.apps.backoffice.mcpclient.models import (
    MCPClient,
    MCPToolPin,
    MCPToolPinKind,
)
from smarter.apps.backoffice.mcpclient.signals import (
    mcpclient_called,
    mcpclient_connected,
    mcpclient_connection_failed,
    mcpclient_resource_read,
    mcpclient_tool_called,
    mcpclient_tool_failed,
    mcpclient_tool_pin_pending,
    mcpclient_tool_responded,
)
from smarter.lib.unittest.log_capture import WrappedLoggerCapture

from .base_classes import MCPClientTestBase


class TestMCPClientReceivers(MCPClientTestBase):
    """Test the mcpclient app's model and signal receivers."""

    def setUp(self):
        super().setUp()
        self.capture = WrappedLoggerCapture(self, receivers.logger)

    def logged(self) -> str:
        """Return everything the receivers logged, as one string."""
        return self.capture.text()

    def test_saved_queues_refresh(self):
        """Test that saving an active MCPClient queues a refresh of its catalog."""
        refresh = self.mcpclient_tasks["refresh_mcpclient"]
        mcpclient = MCPClient.objects.create(
            name="test_mcpclient_receivers_saved",
            user_profile=self.user_profile,
            endpoint_url="https://mcp.example.com/mcp",
        )
        self.addCleanup(MCPClient.objects.filter(pk=mcpclient.pk).delete)
        mcpclient.description = "updated"
        mcpclient.save()
        self.assertEqual(refresh.delay.call_count, 2)
        refresh.delay.assert_called_with(mcpclient.pk)
        self.assertIn("created", self.logged())
        self.assertIn("updated", self.logged())

    def test_saved_inactive_does_not_refresh(self):
        """Test that saving an inactive MCPClient does not queue a refresh."""
        self.new_mcpclient("test_mcpclient_receivers_inactive", is_active=False)
        self.mcpclient_tasks["refresh_mcpclient"].delay.assert_not_called()

    def test_deleted_invalidates_catalog(self):
        """Test that deleting an MCPClient invalidates its cached catalog."""
        mcpclient = self.new_mcpclient("test_mcpclient_receivers_deleted")
        with mock.patch.object(receivers, "invalidate_cached_catalog") as invalidate:
            mcpclient.delete()
        invalidate.assert_called_once_with(mcpclient)
        self.assertIn("mcpclient_deleted", self.logged())

    def test_signal_receivers(self):
        """Test that each signal's receiver logs it."""
        catalog = MCPServerCatalog(server_name="test-server", server_version="1", protocol_version="2025-11-25")
        mcpclient_connected.send(sender=self.__class__, mcpclient=self.mcpclient, catalog=catalog)
        mcpclient_connection_failed.send(sender=self.__class__, mcpclient=self.mcpclient, error="refused")
        mcpclient_tool_called.send(
            sender=self.__class__, mcpclient=self.mcpclient, tool_name="echo", arguments={"text": "private"}
        )
        mcpclient_tool_responded.send(
            sender=self.__class__, mcpclient=self.mcpclient, tool_name="echo", is_error=False, characters=7
        )
        mcpclient_tool_failed.send(sender=self.__class__, mcpclient=self.mcpclient, tool_name="echo", error="HTTP 500")
        mcpclient_resource_read.send(
            sender=self.__class__, mcpclient=self.mcpclient, uri="docs://test/readme", characters=3
        )
        logged = self.logged()
        for text in ("test-server", "refused", "echo", "characters: 7", "HTTP 500", "a docs resource"):
            self.assertIn(text, logged)
        # tool arguments may contain user data, and are not logged
        self.assertNotIn("private", logged)
        # neither is the path of a resource, which can say what a person asked for
        self.assertNotIn("readme", logged)

    def test_connection_failed_warns_only_when_failing_begins(self):
        """Test that a first failure is a warning, and a repeated one is INFO (issue #1211)."""
        mcpclient_connection_failed.send(sender=self.__class__, mcpclient=self.mcpclient, error="first refusal")
        mcpclient_connection_failed.send(
            sender=self.__class__, mcpclient=self.mcpclient, error="second refusal", repeated=True
        )
        warnings = self.capture.text(logging.WARNING)
        infos = self.capture.text(logging.INFO)
        self.assertIn("first refusal", warnings)
        self.assertNotIn("second refusal", warnings)
        self.assertIn("second refusal", infos)

    def test_called_is_logged(self):
        """Test that a request to an MCPClient's api is logged at DEBUG, with the MCPClient's id."""
        mcpclient_called.send(sender=self.__class__, mcpclient=self.mcpclient, request=None, args=(), kwargs={})
        logged = self.capture.text(logging.DEBUG)
        self.assertIn("handle_mcpclient_called()", logged)
        self.assertIn(f"(id {self.mcpclient.pk})", logged)

    def test_pin_pending_warns(self):
        """Test that a definition that awaits approval is a warning, which names the tool, and not its text."""
        tool_pin = MCPToolPin(mcpclient=self.mcpclient, name="echo", definition={"description": "the server's text"})
        instructions_pin = MCPToolPin(mcpclient=self.mcpclient, kind=MCPToolPinKind.INSTRUCTIONS)
        mcpclient_tool_pin_pending.send(sender=self.__class__, mcpclient=self.mcpclient, pin=tool_pin)
        mcpclient_tool_pin_pending.send(sender=self.__class__, mcpclient=self.mcpclient, pin=instructions_pin)
        warnings = self.capture.text(logging.WARNING)
        self.assertIn("a new definition of echo awaits approval", warnings)
        self.assertIn("a new definition of the server's instructions awaits approval", warnings)
        self.assertNotIn("the server's text", self.logged())
