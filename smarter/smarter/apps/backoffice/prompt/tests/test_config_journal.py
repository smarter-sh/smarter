"""Test that an LLMClient configuration is journaled, with its chat thread, as the client received it."""

import secrets
from http import HTTPStatus
from unittest.mock import patch

from django.test import Client

from smarter.apps.backoffice.prompt.contract.const import CHAT_CONTRACT_V2_CAPABILITY
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.tests.thread_rows import store_thread
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    marked,
    note_message,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.journal.models import SAMJournal
from smarter.apps.core.journal.tasks.entries import create_journal_entry
from smarter.apps.core.journal.tasks.queue import queue_journal_entry
from smarter.apps.frontoffice.llmclient.api.v1.urls import LLMClientApiV1ReverseViews
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib import json
from smarter.lib.django.shortcuts import reverse
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import assistant_message, system_message, user_message

MESSAGES = [
    marked(system_message("You are a test."), False),
    marked(user_message("hello"), False),
    marked(assistant_message("hi there"), True),
    marked(note_message("a failure", role=OpenAIMessageKeys.SMARTER_ERROR_KEY), True),
]
"""A saved conversation, with Smarter's own messages and fields."""


class TestPromptConfigJournal(TestAccountMixin):
    """Test that a configuration is journaled as the client received it."""

    def setUp(self):
        super().setUp()
        self.llmclient = LLMClient.objects.create(
            name=f"test_prompt_journal_{self.hash_suffix}",
            user_profile=self.user_profile,
            default_model="gpt-test",
            default_system_role="You are a test.",
            app_welcome_message="Welcome!",
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)
        self.addCleanup(Prompt.objects.filter(llmclient=self.llmclient).delete)
        self.prompt = Prompt.objects.create(
            session_key=secrets.token_hex(32),
            user_profile=self.user_profile,
            llmclient=self.llmclient,
            ip_address="192.1.1.1",
            user_agent="unit test",
            url="https://www.example.com",
        )
        store_thread(self.prompt, MESSAGES)
        self.client = Client()
        self.client.force_login(self.admin_user)
        switch = patch("smarter.lib.django.waffle.switch_is_active", return_value=True)
        switch.start()
        self.addCleanup(switch.stop)

    def config(self, **headers):
        """POST the configuration api, and return its response, the queued entry, and its JSON payload."""
        name = LLMClientApiV1ReverseViews.chat_config_view_by_hashed_id
        path = reverse(f"{LLMClientApiV1ReverseViews.namespace}:{name}", kwargs={"hashed_id": self.llmclient.hashed_id})
        queued: list[dict] = []
        with (
            patch("smarter.apps.core.journal.http.queue_journal_entry", side_effect=queue_journal_entry),
            patch.object(create_journal_entry, "delay", side_effect=queued.append),
        ):
            response = self.client.post(
                f"{path}?session_key={self.prompt.session_key}", data="{}", content_type="application/json", **headers
            )
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        self.assertEqual(len(queued), 1)
        return response, queued[0]

    def test_config_is_journaled(self):
        """Test that the journal records exactly what the client received."""
        for contract, headers in (
            (2, {"HTTP_X_SMARTER_CAPABILITIES": CHAT_CONTRACT_V2_CAPABILITY}),
            (1, {"HTTP_X_SMARTER_CLIENT": "@smarter.sh/ui-chat"}),
        ):
            with self.subTest(contract=contract):
                response, payload = self.config(**headers)
                sent = json.loads(response.content)
                create_journal_entry(payload)
                entry = SAMJournal.objects.get(key=payload["key"])
                self.addCleanup(entry.delete)
                # the client's copy also carries the entry's own key, which the journal adds to the response
                # after recording it.
                sent_metadata = sent["metadata"]
                self.assertEqual(sent_metadata.pop("key"), payload["key"])
                self.assertEqual(entry.response, sent)
