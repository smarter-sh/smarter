"""Test the sorting of an address field's answer into its parts: :mod:`smarter.apps.frontoffice.interview.formats.addresses`."""

from smarter.apps.frontoffice.interview.engine import step_named
from smarter.apps.frontoffice.interview.formats.addresses import (
    ADDRESS_INSTRUCTIONS,
    MAX_ADDRESS_PART_LENGTH,
    NOT_AN_ADDRESS_TEXT,
    InterviewAddress,
    address_error,
    address_from,
    address_messages,
)
from smarter.apps.frontoffice.interview.tests.helpers import interview_of
from smarter.lib import json
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestAddresses(SmarterTestBase):
    """Test the messages to the LLM, how its reply is read, and what Smarter asks for when a part is missing."""

    def setUp(self):
        super().setUp()
        self.step = step_named(interview_of("delivery.yaml"), "address")

    def test_messages(self):
        """Test that the LLM reads the question and the answer as JSON data, after its instructions."""
        system, user = address_messages(self.step, "100 Main St, Vancouver")
        self.assertEqual(system.get(OpenAIMessageKeys.MESSAGE_CONTENT_KEY), ADDRESS_INSTRUCTIONS)
        question = json.loads(str(user.get(OpenAIMessageKeys.MESSAGE_CONTENT_KEY)))
        self.assertEqual(
            question, {"question": "Where should we deliver the flowers?", "answer": "100 Main St, Vancouver"}
        )

    def test_a_reply(self):
        """Test a reply in a code block, with spaces around its parts and the country in lower case."""
        reply = '```json\n{"line1": " 100 Main St ", "city": "Vancouver", "region": "BC", "country": "ca"}\n```'
        address = address_from(reply)
        self.assertEqual(
            address,
            InterviewAddress(line1="100 Main St", city="Vancouver", region="BC", country="CA"),
        )
        self.assertEqual(address_error(address), "")
        self.assertEqual(address.one_line() if address else "", "100 Main St, Vancouver, BC, CA")

    def test_replies_that_are_not_an_address(self):
        """Test the replies that give no address: not JSON, not an object, a part that isn't text, or is too long."""
        too_long = "x" * (MAX_ADDRESS_PART_LENGTH + 1)
        for reply in (
            "",
            "I can't find an address.",
            "{not json}",
            '["100 Main St"]',
            '{"line1": 100}',
            json.dumps({"line1": too_long}),
        ):
            with self.subTest(reply=reply):
                self.assertIsNone(address_from(reply))

    def test_missing_parts(self):
        """Test what the person is asked for: each missing part, in order, or the whole address."""
        self.assertEqual(address_error(None), NOT_AN_ADDRESS_TEXT)
        self.assertEqual(address_error(InterviewAddress()), NOT_AN_ADDRESS_TEXT)
        self.assertEqual(
            address_error(InterviewAddress(city="Vancouver", country="CA")),
            "Please add the street address, e.g. the number and the street. Then send the whole address again.",
        )
        self.assertEqual(
            address_error(InterviewAddress(line1="100 Main St", country="CA")),
            "Please add the city. Then send the whole address again.",
        )
        # a country that isn't two letters is asked for again.
        self.assertEqual(
            address_error(InterviewAddress(line1="100 Main St", city="Vancouver", country="Canada")),
            "Please add the country. Then send the whole address again.",
        )
