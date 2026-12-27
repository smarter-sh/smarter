"""Test :mod:`smarter.apps.core.journal.context`, the journal entry key and resource of the request being handled."""

from unittest.mock import patch

from smarter.apps.core.journal.context import (
    JOURNAL_KEY_LENGTH,
    current_journal_key,
    current_journal_started,
    current_resource_locator,
    journal_context,
    journal_is_enabled,
    journal_resource,
    new_journal_key,
)
from smarter.apps.core.journal.contract.const import JOURNAL_KEY_PATTERN
from smarter.lib.unittest.base_classes import SmarterTestBase

SWITCH = "smarter.lib.django.waffle.switch_is_active"
LLMCLIENT_LOCATOR = "llmclient-rMTAwMDAwMQx"
PROXY_LOCATOR = "proxy-rMTAwMDAwMgx"


class TestJournalContext(SmarterTestBase):
    """
    Test the journal key and resource that code reads while it handles a request.

    ``journal_context()`` gives the request's journal entry and its charges the same key, but only while the
    ``ENABLE_JOURNAL`` switch is on. Contexts can be nested, and each restores the outer one when it ends, also after an
    exception. :meth:`journal_on` and :meth:`journal_off` patch the switch for one test.
    """

    def journal_on(self) -> None:
        """Turn the ENABLE_JOURNAL switch on, for this test."""
        patcher = patch(SWITCH, return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def journal_off(self) -> None:
        """Turn the ENABLE_JOURNAL switch off, for this test."""
        patcher = patch(SWITCH, return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_new_journal_key(self):
        """A new key is a valid journal key, and different each time."""
        first = new_journal_key()
        second = new_journal_key()
        self.assertEqual(len(first), JOURNAL_KEY_LENGTH)
        self.assertRegex(first, JOURNAL_KEY_PATTERN)
        self.assertNotEqual(first, second)

    def test_journal_is_enabled_follows_the_switch(self):
        with patch(SWITCH, return_value=True):
            self.assertTrue(journal_is_enabled())
        with patch(SWITCH, return_value=False):
            self.assertFalse(journal_is_enabled())

    def test_outside_a_context(self):
        """Outside a context, there is no key and no resource."""
        self.assertIsNone(current_journal_key())
        self.assertIsNone(current_journal_started())
        self.assertEqual(current_resource_locator(), "")

    def test_the_start_of_a_context(self):
        """Each context has its own start, and restores the outer one's."""
        self.journal_on()
        with journal_context(LLMCLIENT_LOCATOR):
            outer = current_journal_started()
            assert outer is not None
            with journal_context(PROXY_LOCATOR):
                inner = current_journal_started()
                assert inner is not None
                self.assertGreaterEqual(inner, outer)
            self.assertEqual(current_journal_started(), outer)
        self.assertIsNone(current_journal_started())

    def test_key_and_locator_while_the_journal_is_on(self):
        """Inside a context, the key that it yields is the current key, and the resource is the one given."""
        self.journal_on()
        with journal_context(LLMCLIENT_LOCATOR) as key:
            self.assertIsNotNone(key)
            assert key is not None
            self.assertRegex(key, JOURNAL_KEY_PATTERN)
            self.assertEqual(current_journal_key(), key)
            self.assertEqual(current_resource_locator(), LLMCLIENT_LOCATOR)
        self.assertIsNone(current_journal_key())
        self.assertEqual(current_resource_locator(), "")

    def test_no_key_while_the_journal_is_off(self):
        """While the journal is off, a context has no key, but still has its resource."""
        self.journal_off()
        with journal_context(LLMCLIENT_LOCATOR) as key:
            self.assertIsNone(key)
            self.assertIsNone(current_journal_key())
            self.assertEqual(current_resource_locator(), LLMCLIENT_LOCATOR)

    def test_context_without_a_resource(self):
        """A context opened without a resource has a key, and an empty resource."""
        self.journal_on()
        with journal_context() as key:
            self.assertEqual(current_journal_key(), key)
            self.assertEqual(current_resource_locator(), "")

    def test_nested_contexts_restore_the_outer_key_and_locator(self):
        """A nested context has its own key and resource, and the outer context's come back when it ends."""
        self.journal_on()
        with journal_context(LLMCLIENT_LOCATOR) as outer_key:
            with journal_context(PROXY_LOCATOR) as inner_key:
                self.assertNotEqual(inner_key, outer_key)
                self.assertEqual(current_journal_key(), inner_key)
                self.assertEqual(current_resource_locator(), PROXY_LOCATOR)
            self.assertEqual(current_journal_key(), outer_key)
            self.assertEqual(current_resource_locator(), LLMCLIENT_LOCATOR)
        self.assertIsNone(current_journal_key())
        self.assertEqual(current_resource_locator(), "")

    def test_context_is_restored_after_an_exception(self):
        """An exception inside a context still restores the key and resource that were current before it."""
        self.journal_on()
        with self.assertRaises(ValueError):
            with journal_context(LLMCLIENT_LOCATOR):
                raise ValueError("the request failed")
        self.assertIsNone(current_journal_key())
        self.assertEqual(current_resource_locator(), "")

    def test_journal_resource_names_the_resource_and_keeps_the_key(self):
        """A journal resource names the entry's resource, keeps the current key, and restores the outer resource."""
        self.journal_on()
        with journal_context(LLMCLIENT_LOCATOR) as key:
            with journal_resource(PROXY_LOCATOR):
                self.assertEqual(current_journal_key(), key)
                self.assertEqual(current_resource_locator(), PROXY_LOCATOR)
            self.assertEqual(current_resource_locator(), LLMCLIENT_LOCATOR)
        with journal_resource(PROXY_LOCATOR):
            self.assertIsNone(current_journal_key())
            self.assertEqual(current_resource_locator(), PROXY_LOCATOR)
        self.assertEqual(current_resource_locator(), "")

    def test_an_empty_journal_resource_keeps_the_current_one(self):
        with journal_context(LLMCLIENT_LOCATOR):
            with journal_resource(""):
                self.assertEqual(current_resource_locator(), LLMCLIENT_LOCATOR)

    def test_journal_resource_is_restored_after_an_exception(self):
        with self.assertRaises(ValueError):
            with journal_resource(PROXY_LOCATOR):
                raise ValueError("the command failed")
        self.assertEqual(current_resource_locator(), "")
