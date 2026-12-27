# pylint: disable=wrong-import-position
"""Test the validation of a Secret's manifest by the SAMSecret model."""

import os

from pydantic_core import ValidationError

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.secret.manifest.models.secret.model import SAMSecret
from smarter.lib.manifest.parsing import read_manifest_file

HERE = os.path.abspath(os.path.dirname(__file__))


class TestSmarterSecretPydanticModel(TestAccountMixin):
    """
    Test that SAMSecret accepts a valid manifest and names the field that makes one invalid.

    Each test reads a manifest file from the ``data`` folder beside this module: a valid one, and three that lack a
    value, lack a description, or have an expiration date that isn't a date. The tests check that the error names the
    field.
    """

    def get_data_full_filepath(self, filename: str) -> str:
        return os.path.join(HERE, "data", filename)

    def test_manifest_initalization_good(self):
        """A valid manifest file is accepted, and serializes to JSON."""

        filespec = self.get_data_full_filepath("secret-good.yaml")
        manifest_data = read_manifest_file(filespec)
        self.assertTrue(manifest_data, msg="the manifest is empty")
        sam_secret = SAMSecret(**manifest_data)

        # dump the pydantic model to a dictionary
        # round_trip_dict = sam_secret.model_dump()
        sam_secret.model_dump_json()
        # assert that everything in content is in round_trip_dict
        # self.assertTrue(dict_is_contained_in(content, round_trip_dict))

    def test_manifest_initalization_bad(self):
        """A manifest without ``spec.config.value`` is rejected."""

        filespec = self.get_data_full_filepath("secret-bad.yaml")
        manifest_data = read_manifest_file(filespec)
        self.assertTrue(manifest_data, msg="the manifest is empty")

        with self.assertRaises(ValidationError) as context:
            SAMSecret(**manifest_data)

        self.assertIn("1 validation error for SAMSecret", str(context.exception))
        self.assertIn("spec.config.value", str(context.exception))
        self.assertIn("Field required [type=missing", str(context.exception))

    def test_manifest_initalization_bad2(self):
        """A manifest without ``metadata.description`` is rejected."""

        filespec = self.get_data_full_filepath("secret-bad2.yaml")
        # parsing checks nothing. The Pydantic model validates the metadata.
        manifest_data = read_manifest_file(filespec)
        with self.assertRaises(ValidationError) as context:
            SAMSecret(**manifest_data)

        self.assertIn("metadata.description", str(context.exception))

    def test_manifest_initalization_bad3(self):
        """A manifest whose ``expiration_date`` isn't a date is rejected."""

        filespec = self.get_data_full_filepath("secret-bad3.yaml")
        manifest_data = read_manifest_file(filespec)
        self.assertTrue(manifest_data, msg="the manifest is empty")

        with self.assertRaises(ValidationError) as context:
            SAMSecret(**manifest_data)

        # Assert that the exception message contains the expected details
        self.assertIn("1 validation error for SAMSecret", str(context.exception))
        self.assertIn("spec.config.expiration_date", str(context.exception))
        self.assertIn("Input should be a valid datetime or date", str(context.exception))
