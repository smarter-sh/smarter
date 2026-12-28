"""Test OrchestratorApiBaseViewSet."""

import os

from django.http import HttpRequest
from django.test import RequestFactory
from rest_framework.test import APIClient

from smarter.apps.backoffice.orchestrator.manifest.brokers.orchestrator import (
    SAMOrchestratorBroker,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.utils import get_readonly_yaml_file
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.parsing import parse_manifest
from smarter.lib.openai.messages import assistant_message, system_message, user_message
from smarter.lib.typing import SmarterDictType

from ..base import OrchestratorApiBaseViewSet

HERE = os.path.abspath(os.path.dirname(__file__))


logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ORCHESTRATOR])


# pylint: disable=too-many-instance-attributes
class TestOrchestratorApiBaseViewSet(TestAccountMixin):
    """Test SAM Orchestrator Broker."""

    manifest: SmarterDictType
    manifest_data: SmarterDictType
    request: HttpRequest
    client: APIClient
    kwargs: SmarterDictType
    broker: SAMOrchestratorBroker
    harness_llmclient: LLMClient

    # pylint: disable=W0212
    @classmethod
    def create_chat_request(cls, url: str) -> HttpRequest:
        """Create a POST request whose body is a sample chat."""
        factory = RequestFactory()
        json_data = {
            "session_key": "6f3bdd1981e0cac2de5fdc7afc2fb4e565826473a124153220e9f6bf49bca67b",
            "messages": [
                system_message("You are a helpful assistant."),
                assistant_message("Welcome to Smarter!. Following are some example prompts: blah blah blah"),
                {"role": "smarter", "content": 'Tool call: function_calling_plugin_0002({"inquiry_type":"about"})'},
                user_message("Hello, World!"),
            ],
        }
        body = json.dumps(json_data).encode("utf-8")
        request: HttpRequest = factory.post(path=url, data=body, content_type="application/json")
        return request

    @classmethod
    def setUpClass(cls):
        """Set up test fixtures."""
        super().setUpClass()
        config_path = os.path.join(HERE, "data/orchestrator.yaml")
        cls.manifest = get_readonly_yaml_file(config_path)
        cls.manifest_data = parse_manifest(cls.manifest)

        cls.request = cls.create_chat_request("/anywhere/")

        cls.request.user = cls.admin_user
        cls.client = APIClient()
        cls.client.force_login(cls.admin_user)
        cls.kwargs = {}

        # name: test_orchestrator
        cls.broker = SAMOrchestratorBroker(
            request=cls.request,
            account=cls.account,
            manifest=cls.manifest_data,
        )

        # the LLMClient that the manifest's harness refers to by name
        cls.harness_llmclient, _ = LLMClient.objects.get_or_create(
            name="test_orchestrator_harness",
            user_profile=cls.user_profile,
            defaults={"description": "Test Orchestrator harness", "version": "1.0.0"},
        )

        cls.broker.apply(request=cls.request, kwargs=cls.kwargs)

    @classmethod
    def tearDownClass(cls):
        """Tear down test fixtures."""
        try:
            cls.broker.delete(request=cls.request, kwargs=cls.kwargs)
        # pylint: disable=W0718
        except Exception:
            pass
        try:
            cls.harness_llmclient.delete()
        # pylint: disable=W0718
        except Exception:
            pass
        finally:
            super().tearDownClass()

    def test_base_class_properties(self):
        base_class = OrchestratorApiBaseViewSet(request=self.request)

        # invoke dispatch method in order to set our class properties
        base_class.dispatch(request=self.request, name=self.broker.orchestrator.name)  # type: ignore

        logger.debug("request=%s name=%s", self.request, self.broker.orchestrator.name)  # type: ignore

    def test_name_of_an_orchestrator_found_by_its_id(self):
        """The name is that of the Orchestrator, from the first time that it is read."""
        orchestrator = self.broker.orchestrator
        view = OrchestratorApiBaseViewSet(request=self.request)
        view._orchestrator = orchestrator
        self.assertEqual(view.name, orchestrator.name)  # type: ignore[union-attr]
        self.assertEqual(view.name, orchestrator.name)  # type: ignore[union-attr]
        self.assertIsNone(OrchestratorApiBaseViewSet(request=self.request).name)
