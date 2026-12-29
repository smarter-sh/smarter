"""Test :mod:`smarter.apps.backoffice.prompt.admin`."""

import secrets

from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory

from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.prompt.models import (
    Prompt,
    PromptPluginUsage,
    PromptToolCall,
)
from smarter.apps.core.account.admin.site import smarter_restricted_admin_site
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient

ID_OFFSET = 900000000
"""What the tests add to a session's id for the id of its row, so that the two ids are never equal."""


class TestPromptHistoryAdmin(TestAccountMixin):
    """Test which rows the admin pages of the tool calls and the plugin usage list."""

    llmclient: LLMClient
    plugin: PluginMeta
    own_prompt: Prompt
    other_prompt: Prompt

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        name = f"test_prompt_admin_{cls.hash_suffix}"
        cls.llmclient = LLMClient.objects.create(name=name, user_profile=cls.user_profile)
        cls.plugin = PluginMeta.objects.create(name=name, user_profile=cls.user_profile, plugin_class="static")
        cls.own_prompt = cls.new_prompt(cls.non_admin_user_profile)
        cls.other_prompt = cls.new_prompt(cls.user_profile)

    @classmethod
    def tearDownClass(cls):
        Prompt.objects.filter(llmclient=cls.llmclient).delete()
        cls.plugin.delete()
        cls.llmclient.delete()
        super().tearDownClass()

    @classmethod
    def new_prompt(cls, user_profile: UserProfile) -> Prompt:
        """Create a chat session of a user, with a tool call and a use of a plugin."""
        prompt = Prompt.objects.create(
            session_key=f"test_prompt_admin_{secrets.token_urlsafe(16)}",
            llmclient=cls.llmclient,
            user_profile=user_profile,
            url="https://localhost:9357/test-prompt-admin",
            ip_address="192.0.2.1",
            user_agent="unittest",
        )
        row_id = ID_OFFSET + prompt.pk
        PromptToolCall.objects.create(pk=row_id, prompt=prompt, function_name="get_weather")
        PromptPluginUsage.objects.create(pk=row_id, prompt=prompt, plugin=cls.plugin)
        return prompt

    def listed_prompts(self, model, user) -> set[int]:
        """Return the ids of the test's chat sessions whose rows a user's admin page lists."""
        request = RequestFactory().get("/admin/")
        request.user = user
        model_admin = smarter_restricted_admin_site._registry[model]  # pylint: disable=W0212
        rows = model_admin.get_queryset(request).filter(prompt__llmclient=self.llmclient)
        return set(rows.values_list("prompt_id", flat=True))

    def test_a_user_sees_the_rows_of_their_own_sessions(self):
        """The pages list the rows of the user's sessions, whose ids differ from the ids of the sessions."""
        for model in (PromptToolCall, PromptPluginUsage):
            with self.subTest(model=model.__name__):
                self.assertEqual(self.listed_prompts(model, self.non_admin_user), {self.own_prompt.pk})

    def test_a_superuser_sees_every_row(self):
        """The pages list the rows of every session to a superuser."""
        for model in (PromptToolCall, PromptPluginUsage):
            with self.subTest(model=model.__name__):
                expected = {self.own_prompt.pk, self.other_prompt.pk}
                self.assertEqual(self.listed_prompts(model, self.admin_user), expected)

    def test_an_anonymous_user_sees_nothing(self):
        """The pages are empty for a user who isn't signed in."""
        for model in (PromptToolCall, PromptPluginUsage):
            with self.subTest(model=model.__name__):
                self.assertEqual(self.listed_prompts(model, AnonymousUser()), set())
