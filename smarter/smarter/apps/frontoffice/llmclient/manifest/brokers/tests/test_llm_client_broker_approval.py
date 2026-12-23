"""Test the LLMClient broker's ``spec.config.approval``: which tool calls wait for an approver, and who approves."""

from typing import Optional

import yaml
from django.test import RequestFactory
from pydantic import ValidationError

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient import (
    SAMLLMClientBroker,
)
from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient.common import (
    SAMLLMClientBrokerError,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.approval import (
    SAMLLMClientSpecConfigApproval,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)
from smarter.lib.manifest.parsing import parse_manifest
from smarter.lib.typing import SmarterDictType, required


class TestLLMClientBrokerApproval(TestAccountMixin, TestLLMClientQueuedTasksMixin):
    """Test applying and describing an LLMClient's approval settings."""

    def setUp(self):
        super().setUp()
        self.name = f"test_approval_{self.hash_suffix}"
        self.addCleanup(LLMClient.objects.filter(name=self.name).delete)

    def broker(self, approval: Optional[SmarterDictType]) -> SAMLLMClientBroker:
        """Return a broker of a manifest with these approval settings."""
        config: SmarterDictType = {"prompt": {"provider": "openai"}}
        if approval is not None:
            config["approval"] = approval
        manifest = {
            "apiVersion": "smarter.sh/v1",
            "kind": "LLMClient",
            "metadata": {"name": self.name, "description": "x", "version": "1.0.0"},
            "spec": {"config": config},
        }
        data = parse_manifest(yaml.safe_dump(manifest))
        request = RequestFactory().post("/api/v1/cli/apply/", data=data, content_type="application/json")
        request.user = self.admin_user
        self.request = request
        broker = SAMLLMClientBroker(request=request, manifest=data, user_profile=self.user_profile)
        return broker

    def apply(self, approval: Optional[SmarterDictType]) -> tuple[LLMClient, Optional[SmarterDictType]]:
        """Apply a manifest with these settings, and return the LLMClient and the settings that describe returns."""
        broker = self.broker(approval)
        response = broker.apply(request=self.request)
        self.assertEqual(response.status_code, 200, response.content[:500])
        described = required(broker.django_orm_to_manifest_dict(), "described")
        return LLMClient.objects.get(name=self.name), described["spec"]["config"]["approval"]

    def test_round_trip(self):
        """The settings are stored as applied, and describe returns them."""
        approval = {"tools": ["send_*"], "approvers": [self.admin_user.username], "expiresAfterHours": 4}
        llmclient, described = self.apply(approval)
        self.assertEqual(described, approval)
        self.assertEqual(llmclient.approval, approval)
        self.assertEqual(llmclient.approval_settings().expiresAfterHours, 4)

    def test_a_manifest_without_it_has_the_defaults(self):
        """Without settings, nothing is stored, describe has none, and the defaults apply."""
        llmclient, described = self.apply(None)
        self.assertIsNone(llmclient.approval)
        self.assertIsNone(described)
        settings = llmclient.approval_settings()
        self.assertEqual(settings.tools, [])
        self.assertEqual(settings.approvers, [])
        self.assertEqual(settings.expiresAfterHours, 24)

    def test_an_approver_must_be_a_user_of_the_account(self):
        """A name that matches nobody of the account is refused, since nobody could decide its requests."""
        broker = self.broker({"approvers": [self.admin_user.username, "nobody_by_this_name"]})
        with self.assertRaises(SAMLLMClientBrokerError) as raised:
            broker.approval_to_django_orm()
        self.assertIn("nobody_by_this_name", str(raised.exception))
        self.assertNotIn(self.admin_user.username, str(raised.exception).split(":")[-1])

    def test_the_limits(self):
        """A request expires after 1 to 720 hours, and no pattern or name is empty."""
        for value in (0, 721):
            with self.subTest(expiresAfterHours=value):
                with self.assertRaises(ValidationError):
                    SAMLLMClientSpecConfigApproval(expiresAfterHours=value)
        with self.assertRaises(ValidationError):
            SAMLLMClientSpecConfigApproval(tools=[""])
        with self.assertRaises(ValidationError):
            SAMLLMClientSpecConfigApproval(approvers=[" "])
