"""
Test :mod:`smarter.lib.manifest.record_locator`, the identifier of one row of a Smarter resource.

A model's own record locators, built from its hashed ids, are tested with
:class:`~smarter.lib.django.models.timestamped_model.TimestampedModel`, in the account app's tests.
"""

import uuid

from django.contrib.auth.models import User

from smarter.lib.manifest.record_locator import (
    models_by_record_locator_prefix,
    parse_record_locator,
    record_locator_prefix,
)
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestRecordLocator(SmarterTestBase):
    """Test the record locators' prefixes, and parsing them."""

    def test_record_locator_prefix(self):
        """Test that a model's prefix is the lower-cased name of its class."""
        self.assertEqual(record_locator_prefix(User), "user")

    def test_models_by_record_locator_prefix(self):
        """Test that each model with record locators is found by its prefix, from a map built once per process."""
        models = models_by_record_locator_prefix()
        self.assertTrue(models)
        for prefix, model in models.items():
            with self.subTest(prefix=prefix):
                self.assertEqual(prefix, record_locator_prefix(model))
                self.assertTrue(callable(getattr(model, "get_object_by_locator", None)))
        # Django's User has no record locators.
        self.assertNotIn(User, models.values())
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
