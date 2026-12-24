"""Test smarter.apps.backoffice.llmtool.api.web.approvals: the Approvals page's list and decide endpoints."""

from http import HTTPStatus

from django.test import Client

from smarter.apps.backoffice.llmtool.api.web.approvals.urls import (
    ToolCallApprovalsApiWebReverseNames,
)
from smarter.apps.backoffice.llmtool.approvals.contract import MAXIMUM_REASON_LENGTH
from smarter.apps.backoffice.llmtool.models import ToolCallApproval
from smarter.lib import json
from smarter.lib.django.shortcuts import reverse

from .base_classes import ApprovalsTestBase


class TestApprovalsWebApi(ApprovalsTestBase):
    """An approver lists their requests and decides one that waits; nobody else learns of them."""

    def client_for(self, user) -> Client:
        """Return a client signed in as a user."""
        client = Client()
        client.force_login(user)
        return client

    def list_url(self) -> str:
        """The list endpoint's url."""
        url = reverse(f"{ToolCallApprovalsApiWebReverseNames.namespace}:{ToolCallApprovalsApiWebReverseNames.listview}")
        return url

    def decide_url(self, approval_id: int) -> str:
        """The decide endpoint's url, for a request."""
        name = f"{ToolCallApprovalsApiWebReverseNames.namespace}:{ToolCallApprovalsApiWebReverseNames.decide}"
        url = reverse(name, kwargs={"approval_id": approval_id})
        return url

    def test_url(self):
        """The endpoints are under the llmtool app's web api."""
        self.assertEqual(self.list_url(), "/api/web/llmtool/approvals/listview/")
        self.assertEqual(self.decide_url(3), "/api/web/llmtool/approvals/decide/3/")

    def test_list(self):
        """The approver sees their requests, newest first; another user sees none."""
        older = self.pending_approval("call_older")
        newer = self.pending_approval("call_newer")
        response = self.client_for(self.admin_user).post(self.list_url())
        self.assertEqual(response.status_code, HTTPStatus.OK)
        objects = response.json()["objects"]
        self.assertEqual([item["id"] for item in objects], [newer.pk, older.pk])
        self.assertEqual(objects[0]["tool"], "send_email")
        self.assertEqual(objects[0]["llmclient"], self.llmclient.name)
        self.assertEqual(objects[0]["requestedBy"], self.non_admin_user.username)
        self.assertTrue(objects[0]["canDecide"])
        response = self.client_for(self.non_admin_user).post(self.list_url())
        self.assertEqual(response.json()["objects"], [])

    def test_decide(self):
        """An approval and a denial are queued with the approver and their note, and answered with 202."""
        for decision, status in (("approve", "approved"), ("deny", "denied")):
            with self.subTest(decision=decision):
                approval = self.pending_approval(f"call_{decision}")
                body = json.dumps({"decision": decision, "reason": "checked"})
                response = self.client_for(self.admin_user).post(
                    self.decide_url(approval.pk), body, content_type="application/json"
                )
                self.assertEqual(response.status_code, HTTPStatus.ACCEPTED)
                self.assertEqual(response.json()["approval"]["id"], approval.pk)
                self.assertFalse(response.json()["approval"]["canDecide"])
                calls = self.llmtool_calls("decide_tool_call_approval")
                self.assertEqual(
                    calls[-1],
                    {
                        "approval_id": approval.pk,
                        "status": status,
                        "decided_by_id": self.admin_user.pk,
                        "reason": "checked",
                    },
                )

    def test_decide_refusals(self):
        """A bad body is 400, another user's request 404, and a request that no longer waits 409."""
        approval = self.pending_approval()
        admin = self.client_for(self.admin_user)
        url = self.decide_url(approval.pk)
        bad = admin.post(url, json.dumps({"decision": "maybe"}), content_type="application/json")
        self.assertEqual(bad.status_code, HTTPStatus.BAD_REQUEST)
        too_long = json.dumps({"decision": "deny", "reason": "x" * (MAXIMUM_REASON_LENGTH + 1)})
        self.assertEqual(admin.post(url, too_long, content_type="application/json").status_code, HTTPStatus.BAD_REQUEST)
        body = json.dumps({"decision": "approve"})
        other = self.client_for(self.non_admin_user).post(url, body, content_type="application/json")
        self.assertEqual(other.status_code, HTTPStatus.NOT_FOUND)
        ToolCallApproval.objects.filter(pk=approval.pk).update(status=ToolCallApproval.Status.EXPIRED)
        late = admin.post(url, body, content_type="application/json")
        self.assertEqual(late.status_code, HTTPStatus.CONFLICT)
        self.assertEqual(self.llmtool_calls("decide_tool_call_approval"), [])
