"""Test the harness's part of media: the media tools that it offers, and who pays for their files."""

from unittest.mock import MagicMock, PropertyMock, patch

from smarter.apps.backoffice.llmtool.media.toolkit import (
    CREATE_IMAGE,
    EDIT_IMAGE,
    MediaToolkit,
)
from smarter.apps.backoffice.llmtool.toolkit_loaders import MEDIA, toolkit_loader
from smarter.apps.backoffice.provider.services.text_completion.lib.harness import (
    SmarterHarness,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.media import (
    SAMLLMClientSpecConfigMedia,
)
from smarter.lib.openai.messages import system_message, user_message
from smarter.lib.openai.model_quirks import TOOLS_UNSUPPORTED_MODELS
from smarter.lib.unittest.base_classes import SmarterTestBase

IMAGE_SETTINGS = SAMLLMClientSpecConfigMedia.model_validate({"images": {}})
"""An LLMClient that draws."""


class TestHarnessMedia(SmarterTestBase):
    """Test the media tools that the harness offers."""

    def setUp(self):
        super().setUp()
        self.client = SmarterHarness.__new__(SmarterHarness)
        self.client._messages = [system_message("You are a test."), user_message("Draw me an apple.")]
        self.client.tools = None
        self.client.offered_toolkits = {}
        self.client.offered_functions = {}
        self.client.guardrail_pipeline = None
        self.client.model = "gpt-test"
        self.client._prompting_user_profile = MagicMock(record_locator="user-1")
        self.client._prompting_user_profile.account.record_locator = "account-1"
        self.client._prompting_user_profile.user.pk = 7
        self.client._smarter_api_key = MagicMock(record_locator="key-1")
        self.prompt = MagicMock(pk=11)
        self.prompt.llmclient.record_locator = "llmclient-4"
        self.prompt.llmclient.provider = "openai"
        self.prompt.llmclient.media_settings.return_value = IMAGE_SETTINGS
        self.client._prompt = self.prompt

    def test_the_media_tools_are_offered(self):
        self.client.offer_toolkits([toolkit_loader(MEDIA)])
        toolkit = self.client.toolkit_named(MEDIA)
        assert isinstance(toolkit, MediaToolkit)
        self.assertEqual([tool["function"]["name"] for tool in self.client.tools or []], [CREATE_IMAGE, EDIT_IMAGE])
        self.assertEqual(set(self.client.offered_functions), {CREATE_IMAGE, EDIT_IMAGE})
        self.assertEqual(toolkit.charged_locators, ["llmclient-4", "user-1", "account-1", "key-1"])
        self.assertEqual((toolkit.user_id, toolkit.prompt_id, toolkit.default_provider), (7, 11, "openai"))
        self.assertIs(self.client.tool_dispatcher().toolkit_for(CREATE_IMAGE), toolkit)

    def test_nobody_billed(self):
        """Without a person to bill or an api key, only the LLMClient pays."""
        self.client._smarter_api_key = None
        with patch.object(SmarterHarness, "billed_user_profile", new_callable=PropertyMock, return_value=None):
            charged, user_id = self.client.media_charges("llmclient-4")
        self.assertEqual((charged, user_id), (["llmclient-4"], None))

    def test_no_media_tools(self):
        """Nothing is offered without media settings, without tools that the manifest sets up, or to a model without tools."""
        self.prompt.llmclient.media_settings.return_value = None
        self.client.offer_toolkits([toolkit_loader(MEDIA)])
        self.assertIsNone(self.client.toolkit_named(MEDIA))
        transcription_only = SAMLLMClientSpecConfigMedia.model_validate({"transcription": {}})
        self.prompt.llmclient.media_settings.return_value = transcription_only
        self.client.offer_toolkits([toolkit_loader(MEDIA)])
        self.assertIsNone(self.client.toolkit_named(MEDIA))
        self.prompt.llmclient.media_settings.return_value = IMAGE_SETTINGS
        self.client.model = sorted(TOOLS_UNSUPPORTED_MODELS)[0]
        self.client.offer_toolkits([toolkit_loader(MEDIA)])
        self.assertIsNone(self.client.toolkit_named(MEDIA))
        self.client._prompt = None
        self.client.offer_toolkits([toolkit_loader(MEDIA)])
        self.assertIsNone(self.client.tools)
