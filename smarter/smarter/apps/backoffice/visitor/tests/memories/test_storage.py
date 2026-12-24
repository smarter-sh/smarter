"""Test :mod:`smarter.apps.backoffice.visitor.memories.storage`, and the tasks that call it."""

from smarter.apps.backoffice.visitor.memories.storage import delete_memory, save_memory
from smarter.apps.backoffice.visitor.models import Visitor, VisitorMemory
from smarter.apps.backoffice.visitor.tasks.memories import (
    delete_visitor_memory,
    save_visitor_memory,
)

from .base import MemoriesTestBase


class TestMemoryStorage(MemoriesTestBase):
    """Test saving and deleting a visitor's facts, as the worker does."""

    def test_save_keeps_the_newest(self):
        """A visitor keeps at most maxMemories facts: saving one more deletes the oldest."""
        for text in ("one", "two", "three"):
            save_memory(self.visitor.pk, self.prompt.pk, text, self.MAX_MEMORIES)
        memory_id = save_memory(self.visitor.pk, self.prompt.pk, "four", self.MAX_MEMORIES)
        assert memory_id is not None
        self.assertEqual(self.texts(), ["two", "three", "four"])
        memory = VisitorMemory.objects.get(pk=memory_id)
        self.assertEqual(memory.prompt_id, self.prompt.pk)  # type: ignore[attr-defined]

    def test_save_for_a_forgotten_visitor(self):
        """A visitor forgotten before the worker ran gets no fact."""
        missing = Visitor.objects.order_by("-pk").values_list("pk", flat=True).first() or 0
        self.assertIsNone(save_memory(missing + 1000, None, "one", self.MAX_MEMORIES))

    def test_delete(self):
        memory = self.remember("Prefers metric units.")
        self.assertTrue(delete_memory(self.visitor.pk, memory.pk))
        self.assertFalse(delete_memory(self.visitor.pk, memory.pk))
        self.assertEqual(self.texts(), [])

    def test_delete_only_the_visitors_own(self):
        """An id of another visitor's fact deletes nothing."""
        memory = self.remember("Prefers metric units.")
        self.assertFalse(delete_memory(self.visitor.pk + 1000, memory.pk))
        self.assertEqual(self.texts(), ["Prefers metric units."])

    def test_the_tasks(self):
        memory_id = save_visitor_memory(self.visitor.pk, self.prompt.pk, "one", self.MAX_MEMORIES)
        assert memory_id is not None
        self.assertEqual(self.texts(), ["one"])
        self.assertTrue(delete_visitor_memory(self.visitor.pk, memory_id))
        self.assertEqual(self.texts(), [])

    def test_forgetting_a_visitor_deletes_their_facts(self):
        """Facts are deleted with their visitor, so "forget me" and retention need nothing of their own."""
        memory = self.remember("Prefers metric units.")
        Visitor.objects.filter(pk=self.visitor.pk).delete()
        self.assertFalse(VisitorMemory.objects.filter(pk=memory.pk).exists())
        self.assertEqual(str(memory), f"{self.visitor.pk} - {memory.pk}")
