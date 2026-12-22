"""Test :mod:`smarter.apps.backoffice.visitor.profiles.threads`."""

from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    identified,
    message_id_of,
)
from smarter.apps.backoffice.visitor.profiles.threads import answering_message_ids
from smarter.lib.openai.messages import assistant_message, tool_message, user_message
from smarter.lib.unittest.base_classes import SmarterTestBase

from .data import tool_call


class TestThreads(SmarterTestBase):
    """Test finding the tool calls that wrote an answer, without the database."""

    def test_answering_message_ids(self):
        calling = identified(assistant_message(None, [tool_call("c1", "f", {})]))
        answer = identified(assistant_message("done"))
        earlier = identified(assistant_message(None, [tool_call("c0", "f", {})]))
        messages = [
            user_message("first"),
            earlier,
            tool_message("r0", "c0"),
            identified(assistant_message("first answer")),
            user_message("second"),
            calling,
            tool_message("r1", "c1"),
            answer,
        ]
        self.assertEqual(answering_message_ids(messages, message_id_of(answer)), [message_id_of(calling)])
        self.assertEqual(answering_message_ids(messages, "missing"), [])
