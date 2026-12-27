"""Test the base Pydantic models and field validators of :mod:`smarter.apps.core.manifest.models`."""

from typing import Any, Optional

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.manifest.models import (
    AbstractSAMBase,
    AbstractSAMMetadataBase,
    SAMDependency,
    SmarterBasePydanticModel,
)
from smarter.common.api import SmarterApiVersions
from smarter.lib.manifest.exceptions import SAMValidationError


class Thing(SmarterBasePydanticModel):
    """
    A concrete subclass of SmarterBasePydanticModel, with which the tests exercise its constructor and validators.

    The base model has no fields of its own to validate, so :class:`TestSmarterBasePydanticModel` creates instances of
    this class.
    """

    label: Optional[str] = None


class TestSmarterBasePydanticModel(TestAccountMixin):
    """
    Test the constructor that every manifest model inherits, and its handling of ``None`` strings.

    A model can be created with a user, a user profile or neither, and a field whose value is the string ``None``
    becomes None. The tests create :class:`Thing` with the test account's user and profile.
    """

    def test_user_profile(self):
        # the owner is a keyword argument of the constructor, not a field, so it is passed as a dict of any values.
        owner: dict[str, Any] = {"user_profile": self.user_profile}
        thing = Thing(label="a", **owner)
        self.assertEqual(thing.user_profile, self.user_profile)
        self.assertEqual(thing.user, self.admin_user)

    def test_user(self):
        owner: dict[str, Any] = {"user": self.admin_user}
        thing = Thing(label="a", **owner)
        self.assertEqual(thing.user_profile, self.user_profile)
        self.assertEqual(thing.user, self.admin_user)

    def test_no_user(self):
        thing = Thing(label="a")
        self.assertIsNone(thing.user)
        self.assertIsNone(thing.user_profile)

    def test_none_strings(self):
        self.assertIsNone(Thing(label="None").label)
        self.assertIsNone(Thing(label="").label)
        self.assertEqual(Thing(label="x").label, "x")

    def test_dependency(self):
        self.assertEqual(SAMDependency(kind="LLMClient", name="a").name, "a")


class TestMetadataValidators(TestAccountMixin):
    """
    Test the validators of a manifest's metadata: its name, version, tags and annotations.

    Annotations are accepted as a map, as the legacy list of maps, or as JSON, and always become a map of strings. The
    validators are exercised through a concrete metadata model.
    """

    def test_name(self):
        validate = AbstractSAMMetadataBase.validate_name
        self.assertEqual(validate(" a_name "), "a_name")
        self.assertEqual(validate("a-name"), "a_name")
        self.assertEqual(validate("aName"), "aname")
        for value in (1, "", "a" * 51, "<bad name>"):
            with self.subTest(value=value):
                with self.assertRaises(SAMValidationError):
                    validate(value)

    def test_version(self):
        validate = AbstractSAMMetadataBase.validate_version
        self.assertEqual(validate("1.0.0"), "1.0.0")
        self.assertIsNone(validate(""))
        self.assertIsNone(validate(None))
        with self.assertRaises(SAMValidationError):
            validate("not a version")

    def test_tags(self):
        validate = AbstractSAMMetadataBase.validate_tags
        self.assertIsNone(validate(None))
        self.assertEqual(validate([" a ", 1]), ["a", "1"])
        with self.assertRaises(SAMValidationError):
            validate(["<bad tag>"])

    def test_annotations(self):
        """Test that annotations are a map of strings, from a map, a legacy list, or JSON."""
        validate = AbstractSAMMetadataBase.normalize_annotations
        self.assertIsNone(validate(None))
        self.assertEqual(validate('[{"a": 1}]'), {"a": "1"})
        self.assertEqual(validate({"smarter.sh/a": "b", "c": None}), {"smarter.sh/a": "b", "c": ""})
        self.assertEqual(validate([{"smarter.sh/a": True}]), {"smarter.sh/a": "true"})
        for value in (
            "not json",
            ["not a dict"],
            [{"bad key!": "b"}],
            [{"a": object()}],
            {"a": ["a", "list"]},
            {"a": "x" * 300 * 1024},
        ):
            with self.subTest(value=value):
                with self.assertRaises(SAMValidationError):
                    validate(value)


class TestAbstractSAMBaseValidators(TestAccountMixin):
    """
    Test the validators of a manifest's top level: its apiVersion and its metadata.

    Every kind's manifest model inherits them from AbstractSAMBase. The tests check the versions that are accepted, and
    the errors for the others.
    """

    def test_api_version(self):
        validate = AbstractSAMBase.validate_apiVersion
        self.assertEqual(validate("smarter.sh/v1"), "smarter.sh/v1")
        for value in (None, "", "smarter.sh/v9"):
            with self.subTest(value=value):
                with self.assertRaises(SAMValidationError):
                    validate(value)

    def test_api_versions(self):
        self.assertEqual(SmarterApiVersions.all(), ["smarter.sh/v0", "smarter.sh/v1"])

    def test_metadata(self):
        metadata = AbstractSAMBase.validate_metadata({"name": "a_name", "description": "d", "version": "1.0.0"})
        self.assertIsInstance(metadata, AbstractSAMMetadataBase)
        self.assertIs(AbstractSAMBase.validate_metadata(metadata), metadata)
