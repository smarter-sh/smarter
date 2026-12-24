"""Test LLMClientApiBaseViewSet."""

import os

from django.http import HttpRequest
from django.test import RequestFactory
from rest_framework.test import APIClient

from smarter.apps.backoffice.llmtool.manifest.controller import PluginController
from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient import (
    SAMLLMClientBroker,
)
from smarter.common.utils import get_readonly_yaml_file
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.parsing import parse_manifest
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import assistant_message, system_message, user_message
from smarter.lib.typing import SmarterDictType, required

from ..base import LLMClientApiBaseViewSet

HERE = os.path.abspath(os.path.dirname(__file__))
PLUGIN_MANIFESTS = ("everlasting-gobstopper.yaml", "example-configuration.yaml")
"""The plugins that data/llm_client.yaml lists: copies of examples from https://github.com/smarter-sh/example-manifests."""
PLUGIN_NAMES = ("everlasting_gobstopper", "example_configuration")


logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])


# pylint: disable=too-many-instance-attributes
class TestLLMClientApiBaseViewSet(TestAccountMixin):
    """Test SAM LLMClient Broker."""

    manifest: SmarterDictType
    manifest_data: SmarterDictType
    request: HttpRequest
    client: APIClient
    kwargs: SmarterDictType
    broker: SAMLLMClientBroker

    # pylint: disable=W0212
    @classmethod
    def create_generic_request(cls, url: str = "http://example.com") -> HttpRequest:
        factory = RequestFactory()
        json_data = {
            "session_key": "6f3bdd1981e0cac2de5fdc7afc2fb4e565826473a124153220e9f6bf49bca67b",
            "messages": [
                system_message("You are a helpful assistant."),
                assistant_message("Welcome to Smarter!. Following are some example prompts: blah blah blah"),
                {
                    OpenAIMessageKeys.MESSAGE_ROLE_KEY: OpenAIMessageKeys.SMARTER_MESSAGE_KEY,
                    OpenAIMessageKeys.MESSAGE_CONTENT_KEY: 'Tool call: function_calling_plugin_0002({"inquiry_type":"about"})',
                },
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
        config_path = os.path.join(HERE, "data/llm_client.yaml")
        cls.manifest = get_readonly_yaml_file(config_path)
        cls.manifest_data = parse_manifest(cls.manifest)

        cls.request = cls.create_generic_request("/anywhere/")

        cls.request.user = cls.admin_user
        cls.client = APIClient()
        cls.client.force_login(cls.admin_user)
        cls.kwargs = {}

        # name: test_llmclient
        cls.broker = SAMLLMClientBroker(
            request=cls.request,
            account=cls.account,
            manifest=cls.manifest_data,
        )

        # the plugins that the LLMClient's manifest lists, created for the test's own user profile. Not with
        # apply_manifest: the admin user is a superuser, so it would find and update another account's plugin
        # of the same name, e.g. the Smarter admin's.
        for filename in PLUGIN_MANIFESTS:
            controller = PluginController(
                user_profile=cls.user_profile, manifest=get_readonly_yaml_file(os.path.join(HERE, "data", filename))
            )
            if controller.plugin is None:
                raise RuntimeError(f"Failed to create the plugin of {filename}.")

        cls.broker.apply(request=cls.request, kwargs=cls.kwargs)

    @classmethod
    def tearDownClass(cls):
        """Tear down test fixtures."""
        try:
            cls.broker.delete(request=cls.request, kwargs=cls.kwargs)
        # pylint: disable=W0718
        except Exception:
            pass
        finally:
            PluginMeta.objects.filter(user_profile=cls.user_profile, name__in=PLUGIN_NAMES).delete()
            super().tearDownClass()

    def test_base_class_properties(self):
        base_class = LLMClientApiBaseViewSet()
        llmclient = required(self.broker.llmclient, "broker.llmclient")

        # set up the view, as Django does, then invoke dispatch in order to set our class properties
        base_class.setup(self.request, name=llmclient.name)
        base_class.dispatch(self.request, name=llmclient.name)

        logger.debug(f"test_base_class_properties() request={self.request} name={llmclient.name}")
