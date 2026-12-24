"""Test the Proxy app's serializers, :mod:`smarter.apps.backoffice.proxy.serializers`."""

from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.backoffice.proxy.serializers import ProxySerializer
from smarter.lib.openai.model_quirks import TOOLS_REQUIRE_NO_REASONING_MODELS

from .base_classes import ProxyTestBase

PROXY_NAME = "test_serializers_proxy"


class TestProxySerializer(ProxyTestBase):
    """Test the fields that the Prompt Passthrough page reads from the Proxy list api."""

    test_proxy: Proxy

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_proxy = cls.create_proxy(PROXY_NAME)

    def setUp(self):
        super().setUp()
        # the tests set the Provider's default model in memory only, and the next test starts from its own.
        original_default_model = self.provider.default_model
        self.addCleanup(setattr, self.provider, "default_model", original_default_model)

    def tools_reasoning_effort(self, default_model: str):
        """The serialized reasoning effort for tools, with the test Provider's default model set to a model."""
        self.provider.default_model = default_model
        data = ProxySerializer(self.test_proxy).data
        return data["providerDefaultModelToolsReasoningEffort"]

    def test_tools_reasoning_effort_of_a_model_that_needs_none(self):
        """Test that a model which takes function tools only without reasoning asks for reasoning_effort 'none'."""
        self.assertIn("gpt-6-luna", TOOLS_REQUIRE_NO_REASONING_MODELS)
        self.assertEqual(self.tools_reasoning_effort("gpt-6-luna"), "none")

    def test_no_tools_reasoning_effort_for_other_models(self):
        """Test that the models which reject reasoning_effort, or take tools at any effort, get None."""
        for model in ("gpt-4o-mini", "gpt-5.2", "claude-sonnet-4-6", ""):
            with self.subTest(model=model):
                self.assertIsNone(self.tools_reasoning_effort(model))

    def test_provider_default_model(self):
        """Test that the Provider's default model is serialized, and None without one."""
        self.provider.default_model = "gpt-4o-mini"
        self.assertEqual(ProxySerializer(self.test_proxy).data["providerDefaultModel"], "gpt-4o-mini")
        self.provider.default_model = ""
        self.assertIsNone(ProxySerializer(self.test_proxy).data["providerDefaultModel"])
