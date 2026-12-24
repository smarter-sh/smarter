"""Test the chain of LLMClients that a prompt passed through."""

from smarter.apps.backoffice.llmtool.agents.chain import (
    agent_chain_context,
    current_agent_chain,
    is_asked_by_agent,
)
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestAgentChain(SmarterTestBase):
    """Test that each prompt adds its LLMClient for its own length, and the chain says who asked."""

    def test_the_chain_nests(self):
        self.assertEqual(current_agent_chain(), ())
        self.assertFalse(is_asked_by_agent())
        with agent_chain_context(1):
            self.assertEqual(current_agent_chain(), (1,))
            self.assertFalse(is_asked_by_agent())
            with agent_chain_context(2):
                self.assertEqual(current_agent_chain(), (1, 2))
                self.assertTrue(is_asked_by_agent())
            self.assertEqual(current_agent_chain(), (1,))
        self.assertEqual(current_agent_chain(), ())

    def test_a_prompt_without_an_llmclient_leaves_it(self):
        with agent_chain_context(1), agent_chain_context(None):
            self.assertEqual(current_agent_chain(), (1,))

    def test_the_chain_is_restored_after_an_error(self):
        with self.assertRaises(ValueError):
            with agent_chain_context(1):
                raise ValueError("boom")
        self.assertEqual(current_agent_chain(), ())
