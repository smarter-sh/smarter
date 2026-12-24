"""The LLMClient, visitor and chat session that the memory tests share."""

import secrets

from django.utils import timezone

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.visitor.models import Visitor, VisitorMemory
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient


class MemoriesTestBase(TestAccountMixin):
    """An LLMClient that remembers up to three facts about each visitor, one visitor, and a chat session of theirs."""

    MAX_MEMORIES = 3

    def setUp(self):
        super().setUp()
        self.llmclient = LLMClient.objects.create(
            name=f"test_memories_{self.hash_suffix}",
            user_profile=self.user_profile,
            memory={"enabled": True, "maxMemories": self.MAX_MEMORIES},
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)
        now = timezone.now()
        self.visitor = Visitor.objects.create(
            llmclient=self.llmclient, key=secrets.token_hex(32), consented_at=now, last_seen_at=now
        )
        self.addCleanup(Visitor.objects.filter(pk=self.visitor.pk).delete)
        self.prompt = Prompt.objects.create(
            name=f"test_memories_{self.hash_suffix}",
            session_key=secrets.token_hex(32),
            user_profile=self.user_profile,
            llmclient=self.llmclient,
            visitor=self.visitor,
            ip_address="192.1.1.1",
            user_agent="unit test",
            url="https://www.example.com",
        )
        self.addCleanup(Prompt.objects.filter(pk=self.prompt.pk).delete)

    def remember(self, text: str) -> VisitorMemory:
        """Save a fact about the visitor, as the worker would."""
        memory = VisitorMemory.objects.create(visitor=self.visitor, prompt=self.prompt, text=text)
        return memory

    def texts(self) -> list[str]:
        """The visitor's facts, oldest first."""
        rows = VisitorMemory.objects.filter(visitor=self.visitor).order_by("created_at", "pk")
        texts = list(rows.values_list("text", flat=True))
        return texts


__all__ = ["MemoriesTestBase"]
