"""Test :mod:`smarter.apps.backoffice.visitor.memories.context`."""

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.visitor.memories.context import (
    Memory,
    VisitorMemories,
    current_visitor_memories,
    load_visitor_memories,
    visitor_memories_context,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient

from .base import MemoriesTestBase


class TestVisitorMemories(MemoriesTestBase):
    """Test loading a visitor's facts for a prompt, and holding them while the prompt runs."""

    def test_the_newest_facts_oldest_first(self):
        """The prompt reads the LLMClient's maxMemories newest facts, in the order the visitor told them."""
        for text in ("one", "two", "three", "four"):
            self.remember(text)
        memories = load_visitor_memories(self.prompt)
        assert memories is not None
        self.assertEqual([memory.text for memory in memories.memories], ["two", "three", "four"])
        self.assertEqual((memories.visitor_id, memories.prompt_id), (self.visitor.pk, self.prompt.pk))
        self.assertEqual(memories.max_memories, self.MAX_MEMORIES)
        self.assertEqual(memories.ids(), {memory.id for memory in memories.memories})

    def test_a_visitor_without_facts(self):
        """A visitor who agreed has memories, without facts, so that the LLM can save the first."""
        memories = load_visitor_memories(self.prompt)
        assert memories is not None
        self.assertEqual(memories.memories, ())

    def test_no_memories(self):
        """A session without a visitor, or an LLMClient whose owner turned memory off, remembers nobody."""
        self.assertIsNone(load_visitor_memories(None))
        Prompt.objects.filter(pk=self.prompt.pk).update(visitor=None)
        self.prompt.refresh_from_db()
        self.assertIsNone(load_visitor_memories(self.prompt))
        Prompt.objects.filter(pk=self.prompt.pk).update(visitor=self.visitor)
        for memory in (None, {"enabled": False}):
            with self.subTest(memory=memory):
                LLMClient.objects.filter(pk=self.llmclient.pk).update(memory=memory)
                self.prompt.refresh_from_db()
                self.prompt.llmclient.refresh_from_db()
                self.assertIsNone(load_visitor_memories(self.prompt))

    def test_visitor_memories_context(self):
        memories = VisitorMemories(visitor_id=1, prompt_id=2, max_memories=3)
        self.assertIsNone(current_visitor_memories())
        with visitor_memories_context(memories):
            self.assertIs(current_visitor_memories(), memories)
        self.assertIsNone(current_visitor_memories())

    def test_a_fact_is_left_out_of_its_representation(self):
        """A fact is personal data, so a logged memory shows only its id."""
        self.assertNotIn("metric", repr(Memory(id=1, text="Prefers metric units.")))
