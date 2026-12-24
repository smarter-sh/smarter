"""
Test the MCPClient api, :mod:`smarter.apps.backoffice.mcpclient.api.v1.views.views`.

.. note::

    **Experimental.** The MCPClient was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

from http import HTTPStatus
from unittest import mock

from django.urls import reverse
from rest_framework.test import APIClient

from smarter.apps.backoffice.mcpclient.api.v1.urls import (
    MCPClientApiV1ReverseViews as Names,
)
from smarter.apps.backoffice.mcpclient.connection import MCPServerConnection
from smarter.apps.backoffice.mcpclient.exceptions import SmarterMCPClientConnectionError
from smarter.apps.backoffice.mcpclient.models import (
    MCPClient,
    MCPConnectionStatus,
    MCPToolPin,
    MCPToolPinState,
)
from smarter.apps.backoffice.mcpclient.pins import sync_pins
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.apps.core.account.tests.factories import admin_user_factory
from smarter.apps.core.journal.models import SAMJournal
from smarter.lib import json
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.narrowing import json_list

from .base_classes import (
    MCPCLIENT_NAME,
    POISONED,
    TEST_SERVER_NAME,
    MCPClientTestBase,
    catalog,
    mock_mcp_server,
)


def url(name: str, **kwargs) -> str:
    """Return the url of an MCPClient api view."""
    return reverse(f"{Names.namespace}:{name}", kwargs=kwargs)


class TestMCPClientApi(MCPClientTestBase):
    """Test the MCPClient api views, and their permissions."""

    other_admin_user: User
    other_account: Account
    other_user_profile: UserProfile
    other_mcpclient: MCPClient

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.other_admin_user, cls.other_account, cls.other_user_profile = admin_user_factory()
        cls.other_mcpclient = cls.create_mcpclient("test_mcpclient_other_account", user_profile=cls.other_user_profile)

    @classmethod
    def tearDownClass(cls):
        MCPClient.objects.filter(user_profile=cls.other_user_profile).delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.client.force_login(self.admin_user)
        self.addCleanup(self.client.logout)

    def get(self, path: str, status: int = HTTPStatus.OK) -> SmarterDictType:
        """GET a path, assert the status, and return the json."""
        response = self.client.get(path)
        self.assertEqual(response.status_code, status, response.content)
        return json.loads(response.content) if response.content else {}

    def post(self, path: str, data=None, status: int = HTTPStatus.OK) -> SmarterDictType:
        """POST json to a path, assert the status, and return the json."""
        response = self.client.post(path, data=data or {}, format="json")
        self.assertEqual(response.status_code, status, response.content)
        return json.loads(response.content) if response.content else {}

    # -------------------------------------------------------------------------
    # list and detail
    # -------------------------------------------------------------------------
    def test_list(self):
        """Test that the list includes the account's MCPClients, and not another account's."""
        self.client.force_login(self.non_admin_user)
        data = self.get(url(Names.list_view))
        items = json_list(data["results"] if isinstance(data, dict) and "results" in data else data, "items")
        names = [item["name"] for item in items]
        self.assertIn(MCPCLIENT_NAME, names)
        self.assertNotIn(self.other_mcpclient.name, names)

    def test_detail(self):
        """Test the detail view, by hashed id and by id."""
        data = self.get(url(Names.mcpclient_by_hashed_id, hashed_id=self.mcpclient.hashed_id))
        self.assertEqual(data["name"], MCPCLIENT_NAME)
        data = self.get(url(Names.mcpclient_by_id, mcpclient_id=self.mcpclient.pk))
        self.assertEqual(data["name"], MCPCLIENT_NAME)

    def test_detail_other_account(self):
        """Test that another account's MCPClient is not found, for a user who is not a superuser."""
        self.client.force_login(self.non_admin_user)
        self.get(url(Names.mcpclient_by_id, mcpclient_id=self.other_mcpclient.pk), status=HTTPStatus.NOT_FOUND)

    def test_detail_shared(self):
        """Test that a user may read, but not delete, an MCPClient that is shared with them."""
        self.client.force_login(self.non_admin_user)
        self.get(url(Names.mcpclient_by_id, mcpclient_id=self.mcpclient.pk))
        response = self.client.delete(url(Names.mcpclient_by_id, mcpclient_id=self.mcpclient.pk))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        self.assertTrue(MCPClient.objects.filter(pk=self.mcpclient.pk).exists())

    def test_delete(self):
        """Test that the owner may delete their MCPClient."""
        mcpclient = self.new_mcpclient("test_mcpclient_api_delete")
        response = self.client.delete(url(Names.mcpclient_by_id, mcpclient_id=mcpclient.pk))
        self.assertEqual(response.status_code, HTTPStatus.NO_CONTENT)
        self.assertFalse(MCPClient.objects.filter(pk=mcpclient.pk).exists())

    def test_anonymous(self):
        """Test that an anonymous user is refused."""
        self.client.logout()
        response = self.client.get(url(Names.list_view))
        self.assertIn(response.status_code, (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN))

    # -------------------------------------------------------------------------
    # MCP server
    # -------------------------------------------------------------------------
    def test_tools(self):
        """Test that the tools view returns the allowed tools, and the status."""
        with mock_mcp_server():
            data = self.get(url(Names.tools_by_hashed_id, hashed_id=self.mcpclient.hashed_id))
        self.assertEqual(sorted(tool["name"] for tool in data["tools"]), ["add_numbers", "echo", "fail"])
        self.assertEqual(data["serverName"], TEST_SERVER_NAME)
        self.assertEqual(data["status"], MCPConnectionStatus.CONNECTED)

    def test_tools_unreachable(self):
        """Test that an unreachable server is reported as a bad gateway."""
        with mock.patch.object(
            MCPServerConnection, "discover", side_effect=SmarterMCPClientConnectionError("server is down")
        ):
            data = self.get(url(Names.tools_by_id, mcpclient_id=self.mcpclient.pk), status=HTTPStatus.BAD_GATEWAY)
        self.assertIn("server is down", data["detail"])
        self.assertEqual(data["status"], MCPConnectionStatus.ERROR)

    def test_refresh_unreachable(self):
        """Test that a failed reconnection is the error, beside the connection status, as a bad gateway."""
        with mock.patch.object(
            MCPServerConnection, "discover", side_effect=SmarterMCPClientConnectionError("server is down")
        ):
            data = self.post(url(Names.refresh_by_id, mcpclient_id=self.mcpclient.pk), status=HTTPStatus.BAD_GATEWAY)
        self.assertIn("server is down", data["detail"])
        self.assertEqual(data["status"], MCPConnectionStatus.ERROR)
        self.assertEqual(data["name"], self.mcpclient.name)

    def test_refresh(self):
        """Test that the refresh view reconnects, and returns the status."""
        with mock_mcp_server() as guard:
            self.get(url(Names.tools_by_id, mcpclient_id=self.mcpclient.pk))
            data = self.post(url(Names.refresh_by_id, mcpclient_id=self.mcpclient.pk))
        self.assertEqual(guard.call_count, 2)
        self.assertEqual(data["status"], MCPConnectionStatus.CONNECTED)

    def test_refresh_requires_ownership(self):
        """Test that only the owner may refresh an MCPClient."""
        self.client.force_login(self.non_admin_user)
        self.post(url(Names.refresh_by_id, mcpclient_id=self.mcpclient.pk), status=HTTPStatus.NOT_FOUND)

    def test_tool_call(self):
        """Test that the owner may call a tool."""
        with mock_mcp_server():
            data = self.post(
                url(Names.tool_call_by_hashed_id, hashed_id=self.mcpclient.hashed_id, tool_name="add_numbers"),
                data={"a": 1, "b": 2},
            )
        self.assertEqual(data["content"], "3")
        self.assertFalse(data["isError"])

    def test_tool_call_not_allowed(self):
        """Test that a tool that allowedTools does not allow is forbidden."""
        with mock_mcp_server():
            self.post(
                url(Names.tool_call_by_id, mcpclient_id=self.mcpclient.pk, tool_name="secret_admin_tool"),
                status=HTTPStatus.FORBIDDEN,
            )

    def test_tool_call_requires_ownership(self):
        """Test that only the owner may call a tool."""
        self.client.force_login(self.non_admin_user)
        with mock_mcp_server():
            self.post(
                url(Names.tool_call_by_id, mcpclient_id=self.mcpclient.pk, tool_name="echo"),
                data={"text": "hi"},
                status=HTTPStatus.NOT_FOUND,
            )

    # -------------------------------------------------------------------------
    # pins
    # -------------------------------------------------------------------------
    def pinned_mcpclient(self, name: str) -> tuple[MCPClient, MCPToolPin]:
        """Return a throwaway MCPClient whose echo tool changed, and the pin of its changed definition."""
        mcpclient = self.new_mcpclient(f"test_mcpclient_api_pins_{name}")
        sync_pins(mcpclient, catalog())
        sync_pins(mcpclient, catalog(echo=POISONED))
        pending = MCPToolPin.objects.get(mcpclient=mcpclient, name="echo", state=MCPToolPinState.PENDING)
        self.addCleanup(SAMJournal.objects.filter(user=self.admin_user, command__in=["approve", "reject"]).delete)
        return mcpclient, pending

    def test_pins(self):
        """Test that the pins are listed newest first, with each pending one's previous definition to compare with."""
        mcpclient, pending = self.pinned_mcpclient("list")
        data = self.get(url(Names.pins_by_hashed_id, hashed_id=mcpclient.hashed_id))
        self.assertEqual(data["name"], mcpclient.name)
        self.assertTrue(data["pinTools"])
        self.assertEqual(data["pending"], 1)
        self.assertEqual(len(data["pins"]), 4)
        newest = data["pins"][0]
        self.assertEqual(newest["id"], pending.pk)
        self.assertEqual(newest["state"], "pending")
        self.assertEqual(newest["definition"]["description"], POISONED)
        self.assertNotEqual(newest["previousDefinition"]["description"], POISONED)

    def test_pins_of_one_state(self):
        """Test ?state=, and that pending still counts every pending definition."""
        mcpclient, _ = self.pinned_mcpclient("state")
        path = url(Names.pins_by_id, mcpclient_id=mcpclient.pk)
        approved = self.get(path + "?state=approved")
        self.assertEqual({pin["state"] for pin in approved["pins"]}, {"approved"})
        self.assertEqual(len(approved["pins"]), 3)
        self.assertEqual(approved["pending"], 1)
        self.get(path + "?state=maybe", status=HTTPStatus.BAD_REQUEST)

    def test_approve(self):
        """Test that the owner approves a pin, which is journaled, and that the LLM is then offered the tool."""
        mcpclient, pending = self.pinned_mcpclient("approve")
        data = self.post(
            url(Names.pin_decision_by_id, mcpclient_id=mcpclient.pk, pin_id=pending.pk, decision="approve")
        )
        self.assertEqual(data["data"]["state"], "approved")
        self.assertEqual(data["data"]["decidedBy"], self.admin_user.username)
        self.assertIn("echo", data["message"])
        self.assertEqual(data["metadata"]["command"], "approve")
        pending.refresh_from_db()
        self.assertEqual(pending.state, MCPToolPinState.APPROVED)

    def test_reject(self):
        mcpclient, pending = self.pinned_mcpclient("reject")
        data = self.post(
            url(
                Names.pin_decision_by_hashed_id,
                hashed_id=mcpclient.hashed_id,
                pin_id=pending.pk,
                decision="reject",
            )
        )
        self.assertEqual(data["data"]["state"], "rejected")
        self.assertEqual(data["metadata"]["command"], "reject")

    def test_pin_decision_not_found(self):
        """Test that an unknown decision, an unknown pin, and another MCPClient's pin are not found."""
        mcpclient, pending = self.pinned_mcpclient("not_found")
        other, _ = self.pinned_mcpclient("not_found_other")
        cases = [
            (mcpclient.pk, pending.pk, "maybe"),
            (mcpclient.pk, 0, "approve"),
            (other.pk, pending.pk, "approve"),
        ]
        for mcpclient_id, pin_id, decision in cases:
            with self.subTest(mcpclient_id=mcpclient_id, pin_id=pin_id, decision=decision):
                path = url(Names.pin_decision_by_id, mcpclient_id=mcpclient_id, pin_id=pin_id, decision=decision)
                self.post(path, status=HTTPStatus.NOT_FOUND)
        pending.refresh_from_db()
        self.assertEqual(pending.state, MCPToolPinState.PENDING)

    def test_pin_decision_requires_ownership(self):
        """Test that a user who may read the MCPClient, but doesn't own it, can list its pins but not decide."""
        mcpclient, pending = self.pinned_mcpclient("ownership")
        self.client.force_login(self.non_admin_user)
        self.get(url(Names.pins_by_id, mcpclient_id=mcpclient.pk))
        path = url(Names.pin_decision_by_id, mcpclient_id=mcpclient.pk, pin_id=pending.pk, decision="approve")
        self.post(path, status=HTTPStatus.NOT_FOUND)
        pending.refresh_from_db()
        self.assertEqual(pending.state, MCPToolPinState.PENDING)

    def test_pins_of_another_account(self):
        self.client.force_login(self.non_admin_user)
        self.get(url(Names.pins_by_id, mcpclient_id=self.other_mcpclient.pk), status=HTTPStatus.NOT_FOUND)
