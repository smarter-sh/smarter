"""Test the LLMClient broker's ``spec.config.interview``."""

from typing import Optional

import yaml
from django.http import HttpRequest
from django.test import RequestFactory
from smarter_types import SAMKinds

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.interview.models import Interview
from smarter.apps.frontoffice.interview.tests.helpers import interview_of
from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient import (
    SAMLLMClientBroker,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)
from smarter.lib.manifest.broker import SAMBrokerNotFoundError
from smarter.lib.manifest.parsing import parse_manifest
from smarter.lib.typing import SmarterDictType, required


class TestLLMClientBrokerInterview(TestAccountMixin, TestLLMClientQueuedTasksMixin):
    """Test applying and describing the Interview that an LLMClient's chat holds."""

    def setUp(self):
        super().setUp()
        self.name = f"test_interview_{self.hash_suffix}"
        self.interview = interview_of("quiz.yaml")
        self.interview.name = f"quiz_{self.hash_suffix}"
        self.interview.user_profile = self.user_profile
        self.interview.save()
        # cleanups run last in, first out: the LLMClient, which protects its Interview, goes first.
        self.addCleanup(Interview.objects.filter(pk=self.interview.pk).delete)
        self.addCleanup(LLMClient.objects.filter(name=self.name).delete)

    def broker(self, interview: Optional[str]) -> tuple[SAMLLMClientBroker, HttpRequest]:
        """A broker of a manifest that names this Interview, and its request."""
        config: SmarterDictType = {"prompt": {"provider": "openai"}}
        if interview is not None:
            config["interview"] = interview
        manifest = {
            "apiVersion": "smarter.sh/v1",
            "kind": "LLMClient",
            "metadata": {"name": self.name, "description": "x", "version": "1.0.0"},
            "spec": {"config": config},
        }
        data = parse_manifest(yaml.safe_dump(manifest))
        request = RequestFactory().post("/api/v1/cli/apply/", data=data, content_type="application/json")
        request.user = self.admin_user
        broker = SAMLLMClientBroker(request=request, manifest=data, user_profile=self.user_profile)
        return broker, request

    def apply(self, interview: Optional[str]) -> tuple[LLMClient, Optional[str]]:
        """Apply a manifest that names this Interview, and return the LLMClient and the name that describe returns."""
        broker, request = self.broker(interview)
        response = broker.apply(request=request)
        self.assertEqual(response.status_code, 200, response.content[:500])
        described = required(broker.django_orm_to_manifest_dict(), "described")
        return LLMClient.objects.get(name=self.name), described["spec"]["config"]["interview"]

    def test_an_interview(self):
        llmclient, described = self.apply(self.interview.name)
        self.assertEqual(llmclient.interview, self.interview)
        self.assertEqual(described, self.interview.name)
        references = dict(SAMLLMClientBroker.references(llmclient))  # type: ignore[arg-type]
        self.assertEqual(list(references[SAMKinds.INTERVIEW.value]), [self.interview])

    def test_a_manifest_without_it_holds_none(self):
        self.apply(self.interview.name)
        llmclient, described = self.apply(None)
        self.assertIsNone(llmclient.interview)
        self.assertIsNone(described)

    def test_an_interview_that_does_not_exist(self):
        broker, _ = self.broker("nowhere")
        with self.assertRaises(SAMBrokerNotFoundError):
            broker.resolve_interview("nowhere")
        self.assertIsNone(broker.resolve_interview(None))
