"""Test :mod:`smarter.lib.manifest.record_locator`, the identifier of one row of a Smarter resource."""

import uuid

from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.manifest.record_locator import (
    models_by_record_locator_prefix,
    parse_record_locator,
    record_locator_prefix,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

HASHED_ID = LLMClient(id=1).hashed_id


class TestRecordLocator(SmarterTestBase):
    """Test the record locators' prefixes, and parsing them."""

    def test_record_locator_prefix(self):
        """Test that a model's prefix is the one that its record locators start with."""
        self.assertEqual(record_locator_prefix(LLMClient), "llmclient")
        self.assertEqual(LLMClient(id=1).record_locator, f"{record_locator_prefix(LLMClient)}-{HASHED_ID}")

    def test_models_by_record_locator_prefix(self):
        """Test that each model with record locators is found by its prefix, from a map built once per process."""
        models = models_by_record_locator_prefix()
        self.assertIs(models["guardrail"], Guardrail)
        self.assertIs(models["llmclient"], LLMClient)
        self.assertIs(models_by_record_locator_prefix(), models)

    def test_parse_record_locator(self):
        """Test that a record locator splits at its first hyphen, so that a key_id keeps its own."""
        self.assertEqual(parse_record_locator("llmclient-rMTAwMDAxMwx"), ("llmclient", "rMTAwMDAxMwx"))
        key_id = str(uuid.uuid4())
        self.assertEqual(parse_record_locator(f"smarterauthtoken-{key_id}"), ("smarterauthtoken", key_id))
        for not_a_record_locator in ("", "llmclient", "llmclient-", "-rMTAwMDAxMwx"):
            with self.subTest(record_locator=not_a_record_locator):
                with self.assertRaises(ValueError):
                    parse_record_locator(not_a_record_locator)

    def test_record_locators_round_trip(self):
        """Test that a record locator's hashed id is the model's own, so that the url finds the same row."""
        prefix, hashed_id = parse_record_locator(Guardrail(id=42).record_locator)
        self.assertEqual(prefix, record_locator_prefix(Guardrail))
        self.assertEqual(Guardrail.id_from_hashed_id(hashed_id), 42)
