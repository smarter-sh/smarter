"""Test :mod:`smarter.lib.openai.enum`."""

from typing import get_args

from openai.types.chat import ChatCompletionRole
from smarter_types.messages import SMARTER_ERROR_ROLE, SMARTER_NOTE_ROLE, SMARTER_ROLES

from smarter.lib.openai.enum import _OPENAI_ROLE_CONSTANTS, OpenAIMessageKeys
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestOpenAIMessageKeys(SmarterTestBase):
    """Test that OpenAIMessageKeys has every role of the OpenAI protocol, and Smarter's own, apart."""

    def test_every_openai_role_has_a_constant(self):
        """A role that the openai package adds needs a constant here, so that code never spells it."""
        constants = frozenset(_OPENAI_ROLE_CONSTANTS)
        self.assertEqual(constants, frozenset(get_args(ChatCompletionRole)))

    def test_smarter_roles_are_not_openais(self):
        """Smarter's own roles never collide with the protocol's, so that they are never sent to an LLM."""
        self.assertFalse(OpenAIMessageKeys.smarter_roles & OpenAIMessageKeys.all_openai_roles)
        self.assertEqual(
            OpenAIMessageKeys.all_roles, OpenAIMessageKeys.all_openai_roles | OpenAIMessageKeys.smarter_roles
        )

    def test_smarter_roles_come_from_smarter_types(self):
        """Smarter's own roles are smarter-types', which the Smarter Python SDK shares."""
        self.assertEqual(OpenAIMessageKeys.SMARTER_MESSAGE_KEY, SMARTER_NOTE_ROLE)
        self.assertEqual(OpenAIMessageKeys.SMARTER_ERROR_KEY, SMARTER_ERROR_ROLE)
        self.assertEqual(OpenAIMessageKeys.smarter_roles, SMARTER_ROLES)

    def test_client_roles(self):
        """A client may send the roles that Smarter supports, and Smarter's own, but not developer or function."""
        self.assertLessEqual(OpenAIMessageKeys.client_roles, OpenAIMessageKeys.all_roles)
        self.assertLessEqual(OpenAIMessageKeys.smarter_roles, OpenAIMessageKeys.client_roles)
        self.assertNotIn(OpenAIMessageKeys.DEVELOPER_MESSAGE_KEY, OpenAIMessageKeys.client_roles)
        self.assertNotIn(OpenAIMessageKeys.FUNCTION_MESSAGE_KEY, OpenAIMessageKeys.client_roles)
