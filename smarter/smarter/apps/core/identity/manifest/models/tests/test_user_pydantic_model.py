# pylint: disable=wrong-import-position
"""Test :mod:`smarter.apps.core.identity.manifest.models.user`, the Pydantic models of a User manifest."""

import os

from pydantic_core import ValidationError

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.identity.manifest.models.user.model import SAMUser
from smarter.apps.core.identity.manifest.models.user.spec import SAMUserSpecConfig
from smarter.lib import json
from smarter.lib.manifest.parsing import read_manifest_file

HERE = os.path.abspath(os.path.dirname(__file__))


class TestSmarterUserPydanticModel(TestAccountMixin):
    """
    Test which User manifests SAMUser accepts, and that a valid one survives serialization.

    A User manifest describes a person who can sign in, and the accounts to which they belong. SAMUser validates the
    form of the manifest before the broker uses it. For example, ``spec.accounts`` must list each account only once, by
    a well-formed account number. Whether the accounts exist is checked later, by the broker.

    The tests use the models alone, without a broker. They change one field at a time of the valid manifest that
    :meth:`get_good_manifest_data` returns, or read ``data/user-good.yaml``. The tests of empty strings and unknown
    fields accept either outcome, so they don't define a rule.
    """

    def get_data_full_filepath(self, filename: str) -> str:
        """
        Return the path of a file in this directory's ``data`` folder.

        :param filename: The file's name, e.g. ``user-good.yaml``.
        :returns: The file's full path.
        """
        return os.path.join(HERE, "data", filename)

    def get_good_config_data(self):
        """Return a valid ``spec.config`` of a User."""
        return {
            "email": "joe@mail.com",
            "firstName": "John",
            "isActive": True,
            "isStaff": False,
            "lastName": "Doe",
        }

    def get_good_manifest_data(self):
        """Return a valid User manifest."""
        return {
            "apiVersion": "smarter.sh/v1",
            "kind": "User",
            "metadata": {
                "description": "an example user manifest for the Smarter API User",
                "name": "example_user",
                "username": "example_user",
                "version": "1.0.0",
                "tags": ["user", "account"],
                "annotations": {
                    "smarter.sh/created-by": "system",
                    "smarter.sh/created-at": "2024-01-01T00:00:00Z",
                    "smarter.sh/updated-by": "system",
                    "smarter.sh/updated-at": "2024-01-01T00:00:00Z",
                    "smarter.sh/reviewed-by": "admin",
                    "smarter.sh/reviewed-at": "2024-01-02T00:00:00Z",
                },
            },
            "spec": {"config": self.get_good_config_data()},
        }

    def test_accounts(self):
        """``spec.accounts`` is optional, and lists each account once, by a well-formed account number."""
        data = self.get_good_manifest_data()
        self.assertIsNone(SAMUser(**data).spec.accounts)

        data["spec"]["accounts"] = [
            {"accountNumber": "1234-5678-0001", "isAccountAdmin": True},
            {"accountNumber": "1234-5678-0002"},
        ]
        accounts = SAMUser(**data).spec.accounts
        assert accounts is not None
        self.assertEqual(
            [(a.accountNumber, a.isAccountAdmin) for a in accounts],
            [("1234-5678-0001", True), ("1234-5678-0002", False)],
        )

        data["spec"]["accounts"] = [{"accountNumber": "not-an-account"}]
        with self.assertRaisesRegex(Exception, "Invalid account number"):
            SAMUser(**data)

        data["spec"]["accounts"] = [{"accountNumber": "1234-5678-0001"}, {"accountNumber": "1234-5678-0001"}]
        with self.assertRaisesRegex(Exception, "listed only once"):
            SAMUser(**data)

    def test_config_missing_required_fields(self):
        """``spec.config`` is rejected without a required field, and accepted without an optional one."""
        for field in self.get_good_config_data():
            bad = self.get_good_manifest_data()
            del bad["spec"]["config"][field]
            if SAMUserSpecConfig.model_fields[field].is_required():
                with self.assertRaises(ValidationError, msg=f"Missing field: {field}"):
                    SAMUser(**bad)
            else:
                SAMUser(**bad)

    def test_config_invalid_field_types(self):
        """A value of the wrong type is rejected for every field of ``spec.config``."""
        for field, value in self.get_good_config_data().items():
            bad = self.get_good_manifest_data()
            # Use wrong type: str for bool, int for str, etc.
            if isinstance(value, bool):
                bad["spec"]["config"][field] = "notabool"
            else:
                bad["spec"]["config"][field] = 12345
            with self.assertRaises(ValidationError, msg=f"Invalid type for: {field}"):
                SAMUser(**bad)

    def test_config_empty_strings(self):
        """An empty string in ``spec.config`` is either accepted or rejected with a ValidationError."""
        for field, value in self.get_good_config_data().items():
            if isinstance(value, str):
                bad = self.get_good_manifest_data()
                bad["spec"]["config"][field] = ""
                try:
                    SAMUser(**bad)
                except ValidationError:
                    pass  # If model forbids empty, this is expected

    def test_config_extra_fields(self):
        """An unknown field in ``spec.config`` is either accepted or rejected with a ValidationError."""
        bad = self.get_good_manifest_data()
        bad["spec"]["config"]["extra_field"] = "should not be here"
        try:
            SAMUser(**bad)
        except ValidationError:
            pass  # If model is strict, this is expected

    def test_manifest_initalization_good(self):
        """A valid manifest file is accepted, and serializes to JSON."""
        filespec = self.get_data_full_filepath("user-good.yaml")
        manifest_data = read_manifest_file(filespec)
        self.assertTrue(manifest_data, msg="the manifest is empty")
        sam_user = SAMUser(**manifest_data)
        sam_user.model_dump_json()

    def test_user_model_required_fields(self):
        """A manifest without any field is rejected."""
        with self.assertRaises(ValidationError):
            SAMUser()  # type: ignore

    def test_user_model_invalid_field_type(self):
        """A number for the user's email is rejected."""
        filespec = self.get_data_full_filepath("user-good.yaml")
        manifest_data = read_manifest_file(filespec)
        data = manifest_data
        # Example: email should be a string, try passing an int
        if "email" in data.get("spec", {}).get("config", {}):
            data["spec"]["config"]["email"] = 12345
            with self.assertRaises(ValidationError):
                SAMUser(**data)

    def test_user_model_extra_fields(self):
        """An unknown top-level field is either accepted or rejected with a ValidationError."""
        filespec = self.get_data_full_filepath("user-good.yaml")
        manifest_data = read_manifest_file(filespec)
        data = manifest_data
        data["extra_field"] = "should not be here"
        try:
            SAMUser(**data)
        except ValidationError:
            pass  # If model is strict, this is expected

    def test_user_model_child_validation(self):
        """An invalid email in a manifest's ``profile`` is rejected, if the test manifest has one."""
        filespec = self.get_data_full_filepath("user-good.yaml")
        manifest_data = read_manifest_file(filespec)
        data = manifest_data
        # Example: if 'profile' is a nested model with 'email' field
        if "profile" in data and isinstance(data["profile"], dict):
            data["profile"]["email"] = "not-an-email"
            with self.assertRaises(ValidationError):
                SAMUser(**data)

    def test_user_model_serialization(self):
        """The model serializes to a dict and to JSON."""
        filespec = self.get_data_full_filepath("user-good.yaml")
        manifest_data = read_manifest_file(filespec)
        sam_user = SAMUser(**manifest_data)
        model_dict = sam_user.model_dump()
        model_json = sam_user.model_dump_json()
        self.assertIsInstance(model_dict, dict)
        self.assertIsInstance(model_json, str)

    def test_user_model_deserialization(self):
        """The model is rebuilt, unchanged, from its JSON."""
        filespec = self.get_data_full_filepath("user-good.yaml")
        manifest_data = read_manifest_file(filespec)
        sam_user = SAMUser(**manifest_data)
        # Use JSON serialization for both models to avoid datetime vs string mismatches
        model_dict_json = sam_user.model_dump(mode="json")
        model_json = sam_user.model_dump_json()
        # From dict
        model2 = SAMUser(**json.loads(model_json))
        self.assertEqual(model2.model_dump(mode="json"), model_dict_json)
        # From JSON
        model3 = SAMUser(**json.loads(model_json))
        self.assertEqual(model3.model_dump(mode="json"), model_dict_json)
