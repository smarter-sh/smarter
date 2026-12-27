"""Test :meth:`smarter.apps.core.manifest.broker.AbstractBroker.validation_errors`."""

import copy
import os
from typing import ClassVar

import yaml
from pydantic import BaseModel, model_validator

from smarter.apps.backoffice.guardrail.manifest.brokers.guardrail import (
    SAMGuardrailBroker,
)
from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.core.manifest.broker import AbstractBroker
from smarter.apps.core.manifest.models import is_client_manifest
from smarter.common.const import PROJECT_ROOT
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.unittest.base_classes import SmarterTestBase

GUARDRAIL_MANIFEST = os.path.join(
    PROJECT_ROOT, "apps", "backoffice", "guardrail", "manifest", "brokers", "tests", "data", "guardrail.yaml"
)


class RaisesSAMValidationError(BaseModel):
    """
    A model that rejects every manifest with a SAMValidationError, which Pydantic does not wrap.

    :class:`SAMValidationErrorBroker` uses it, so that the tests can check how ``validation_errors()`` reports an
    exception that isn't a Pydantic ``ValidationError``.
    """

    @model_validator(mode="before")
    @classmethod
    def fail(cls, data):
        raise SAMValidationError("the manifest is not valid")


class RaisesEmptyError(BaseModel):
    """
    A model that rejects every manifest with an exception that has no message.

    :class:`EmptyErrorBroker` uses it, so that the tests can check what ``validation_errors()`` reports in place of the
    message.
    """

    @model_validator(mode="before")
    @classmethod
    def fail(cls, data):
        raise RuntimeError()


class RecordsClientManifest(BaseModel):
    """
    A model that accepts every manifest, and records whether it was validated as a client's manifest.

    Its validator appends the result of ``is_client_manifest()`` to the class attribute ``seen``, which the test reads.
    Validators use the same function to decide whether to perform external checks.
    """

    seen: ClassVar[list[bool]] = []

    @model_validator(mode="before")
    @classmethod
    def record(cls, data):
        cls.seen.append(is_client_manifest())
        return {}


class RecordsClientManifestBroker(AbstractBroker):  # pylint: disable=abstract-method
    """
    A broker whose manifest model is :class:`RecordsClientManifest`.

    ``validation_errors()`` is a classmethod, so the tests call it on the class and never create an instance.
    """

    _pydantic_model = RecordsClientManifest  # type: ignore[assignment]


class SAMValidationErrorBroker(AbstractBroker):  # pylint: disable=abstract-method
    """
    A broker whose manifest model is :class:`RaisesSAMValidationError`.

    ``validation_errors()`` is a classmethod, so the tests call it on the class and never create an instance.
    """

    _pydantic_model = RaisesSAMValidationError  # type: ignore[assignment]


class EmptyErrorBroker(AbstractBroker):  # pylint: disable=abstract-method
    """
    A broker whose manifest model is :class:`RaisesEmptyError`.

    ``validation_errors()`` is a classmethod, so the tests call it on the class and never create an instance.
    """

    _pydantic_model = RaisesEmptyError  # type: ignore[assignment]


class TestValidationErrors(SmarterTestBase):
    """
    Test that ``validation_errors()`` reports what is wrong with a manifest, and where, without saving it.

    Each error has a ``loc``, the path of the field as strings, with a message and a type; an exception that Pydantic
    doesn't wrap is reported with an empty ``loc``. The tests start from the guardrail app's valid test manifest, and
    use the broker and model stubs of this module for the exceptions that no real kind raises.
    """

    def setUp(self):
        super().setUp()
        with open(GUARDRAIL_MANIFEST, encoding="utf-8") as f:
            self.manifest = yaml.safe_load(f)
        self.manifest["metadata"]["name"] = "test_validation_errors"
        self.addCleanup(Guardrail.objects.filter(name="test_validation_errors").delete)

    def test_valid(self):
        """Test that a valid manifest has no errors, and is not saved."""
        self.assertEqual(SAMGuardrailBroker.validation_errors(self.manifest), [])
        self.assertFalse(Guardrail.objects.filter(name="test_validation_errors").exists())

    def test_does_not_change_manifest(self):
        """Test that validation does not change the manifest."""
        manifest = copy.deepcopy(self.manifest)
        SAMGuardrailBroker.validation_errors(manifest)
        self.assertEqual(manifest, self.manifest)

    def test_pydantic_errors(self):
        """Test that Pydantic's errors keep their loc, as strings, with a message and a type."""
        manifest = copy.deepcopy(self.manifest)
        del manifest["metadata"]["version"]
        errors = SAMGuardrailBroker.validation_errors(manifest)
        self.assertIn({"loc": ["metadata", "version"], "message": "Field required", "type": "missing"}, errors)
        for error in errors:
            self.assertEqual(set(error.keys()), {"loc", "message", "type"})
            self.assertTrue(all(isinstance(part, str) for part in error["loc"]), error)

    def test_list_index_loc_is_a_string(self):
        """Test that a list index in a loc, e.g. of a detector, is converted to a string."""
        manifest = copy.deepcopy(self.manifest)
        manifest["spec"]["config"]["detectors"] = [{"not": "a detector"}]
        errors = SAMGuardrailBroker.validation_errors(manifest)
        self.assertTrue(errors)
        self.assertTrue(any("0" in error["loc"] for error in errors), errors)
        self.assertTrue(all(isinstance(part, str) for error in errors for part in error["loc"]), errors)

    def test_empty_manifest(self):
        """Test that an empty manifest reports its missing top-level fields."""
        locs = [error["loc"] for error in SAMGuardrailBroker.validation_errors({})]
        for field in ("apiVersion", "kind", "metadata", "spec"):
            self.assertIn([field], locs)

    def test_other_exception(self):
        """Test that a validator's exception other than ValueError is reported with an empty loc, and its message."""
        errors = SAMValidationErrorBroker.validation_errors(self.manifest)
        self.assertEqual(
            errors, [{"loc": [], "message": "the manifest is not valid", "type": SAMValidationError.__name__}]
        )

    def test_exception_without_message(self):
        """Test that an exception without a message is reported with its type's name as its message."""
        errors = EmptyErrorBroker.validation_errors(self.manifest)
        self.assertEqual(errors, [{"loc": [], "message": "RuntimeError", "type": "RuntimeError"}])

    def test_external_checks(self):
        """Test that a manifest is validated as a client's, unless external_checks is False."""
        RecordsClientManifest.seen.clear()
        self.assertEqual(RecordsClientManifestBroker.validation_errors(self.manifest), [])
        self.assertEqual(RecordsClientManifestBroker.validation_errors(self.manifest, external_checks=False), [])
        self.assertEqual(RecordsClientManifest.seen, [True, False])
