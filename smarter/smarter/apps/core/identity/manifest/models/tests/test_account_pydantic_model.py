# pylint: disable=wrong-import-position
"""Test :mod:`smarter.apps.core.identity.manifest.models.account`, the Pydantic models of an Account manifest."""

import os

from pydantic_core import ValidationError

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.identity.manifest.models.account.model import SAMAccount
from smarter.apps.core.identity.manifest.models.account.spec import SAMAccountSpecConfig
from smarter.lib import json
from smarter.lib.manifest.parsing import read_manifest_file

HERE = os.path.abspath(os.path.dirname(__file__))


class TestSmarterAccountPydanticModel(TestAccountMixin):
    """
    Test which Account manifests SAMAccount accepts, and that a valid one survives serialization.

    An Account manifest describes a container for users, such as a company or a department, with its address, language,
    timezone and currency. SAMAccount validates the manifest before the broker uses it, so that a missing name or a
    number in place of a text never reaches the database.

    The tests use the models alone, without a broker. They change one field at a time of the valid manifest that
    :meth:`get_good_manifest_data` returns, or read ``data/account-good.yaml``. The tests of empty strings and unknown
    fields accept either outcome, so they don't define a rule.
    """

    def get_data_full_filepath(self, filename: str) -> str:
        """
        Return the path of a file in this directory's ``data`` folder.

        :param filename: The file's name, e.g. ``account-good.yaml``.
        :returns: The file's full path.
        """
        return os.path.join(HERE, "data", filename)

    def get_good_config_data(self):
        """Return a valid ``spec.config``, with the fields of ``account-good.yaml``."""
        return {
            "address1": "1 Main St",
            "address2": "Suite 100",
            "city": "Cambridge",
            "companyName": "Humble Geniuses, Inc.",
            "country": "USA",
            "currency": "USD",
            "language": "en-US",
            "phoneNumber": "617-555-1212",
            "postalCode": "02139",
            "state": "MA",
            "timezone": "America/New_York",
        }

    def get_good_manifest_data(self):
        """Return a valid manifest, with the fields of ``account-good.yaml``."""
        return {
            "apiVersion": "smarter.sh/v1",
            "kind": "Account",
            "metadata": {
                "accountNumber": "1234-5678-9012",
                "description": "an example Account manifest",
                "name": "example_account",
                "version": "1.0.0",
                "tags": ["production", "backend", "mcdaniel"],
                "annotations": {
                    "smarter.sh/created-by": "mcdaniel",
                    "smarter.sh/project": "smarter-sh",
                },
            },
            "spec": {"config": self.get_good_config_data()},
        }

    def test_config_missing_required_fields(self):
        """``spec.config`` is rejected without a required field, and accepted without an optional one."""
        for field in self.get_good_config_data():
            bad = self.get_good_manifest_data()
            del bad["spec"]["config"][field]
            if SAMAccountSpecConfig.model_fields[field].is_required():
                with self.assertRaises(ValidationError, msg=f"Missing field: {field}"):
                    SAMAccount(**bad)
            else:
                SAMAccount(**bad)

    def test_config_invalid_field_types(self):
        """A number is rejected for every field of ``spec.config``."""
        for field in self.get_good_config_data():
            bad = self.get_good_manifest_data()
            bad["spec"]["config"][field] = 12345  # Int instead of str
            with self.assertRaises(ValidationError, msg=f"Invalid type for: {field}"):
                SAMAccount(**bad)

    def test_config_empty_strings(self):
        """An empty string in ``spec.config`` is either accepted or rejected with a ValidationError."""
        for field in self.get_good_config_data():
            bad = self.get_good_manifest_data()
            bad["spec"]["config"][field] = ""
            try:
                SAMAccount(**bad)
            except ValidationError:
                pass  # If model forbids empty, this is expected

    def test_config_extra_fields(self):
        """An unknown field in ``spec.config`` is either accepted or rejected with a ValidationError."""
        bad = self.get_good_manifest_data()
        bad["spec"]["config"]["extra_field"] = "should not be here"
        try:
            SAMAccount(**bad)
        except ValidationError:
            pass  # If model is strict, this is expected

    def test_manifest_initalization_good(self):
        """A valid manifest file is accepted, and serializes to JSON."""

        filespec = self.get_data_full_filepath("account-good.yaml")
        manifest_data = read_manifest_file(filespec)
        self.assertTrue(manifest_data, msg="the manifest is empty")
        sam_account = SAMAccount(**manifest_data)

        # dump the pydantic model to a dictionary
        # round_trip_dict = sam_account.model_dump()
        sam_account.model_dump_json()

    def test_account_model_required_fields(self):
        """A manifest without any field is rejected."""
        with self.assertRaises(ValidationError):
            SAMAccount()  # type: ignore

    def test_account_model_invalid_field_type(self):
        """A number for a manifest's ``id`` is rejected, if the test manifest has one."""
        filespec = self.get_data_full_filepath("account-good.yaml")
        manifest_data = read_manifest_file(filespec)
        data = manifest_data
        # Assume 'id' is a required string field, try passing an int
        if "id" in data:
            data["id"] = 12345
            with self.assertRaises(ValidationError):
                SAMAccount(**data)

    def test_account_model_extra_fields(self):
        """An unknown top-level field is either accepted or rejected with a ValidationError."""
        filespec = self.get_data_full_filepath("account-good.yaml")
        manifest_data = read_manifest_file(filespec)
        data = manifest_data
        data["extra_field"] = "should not be here"
        try:
            SAMAccount(**data)
        except ValidationError:
            pass  # If model is strict, this is expected

    def test_account_model_child_validation(self):
        """An invalid email in a manifest's ``profile`` is rejected, if the test manifest has one."""
        filespec = self.get_data_full_filepath("account-good.yaml")
        manifest_data = read_manifest_file(filespec)
        data = manifest_data
        # Try corrupting a nested/child field if present
        # Example: if 'profile' is a nested model with 'email' field
        if "profile" in data and isinstance(data["profile"], dict):
            data["profile"]["email"] = "not-an-email"
            with self.assertRaises(ValidationError):
                SAMAccount(**data)

    def test_account_model_serialization(self):
        """The model serializes to a dict and to JSON."""
        filespec = self.get_data_full_filepath("account-good.yaml")
        manifest_data = read_manifest_file(filespec)
        sam_account = SAMAccount(**manifest_data)
        model_dict = sam_account.model_dump()
        model_json = sam_account.model_dump_json()
        self.assertIsInstance(model_dict, dict)
        self.assertIsInstance(model_json, str)

    def test_account_model_deserialization(self):
        """The model is rebuilt, unchanged, from its dict and from its JSON."""
        filespec = self.get_data_full_filepath("account-good.yaml")
        manifest_data = read_manifest_file(filespec)
        sam_account = SAMAccount(**manifest_data)
        model_dict = sam_account.model_dump()
        model_json = sam_account.model_dump_json()
        # From dict
        model2 = SAMAccount(**model_dict)
        self.assertEqual(model2.model_dump(), model_dict)
        # From JSON
        model3 = SAMAccount(**json.loads(model_json))
        self.assertEqual(model3.model_dump(), model_dict)
