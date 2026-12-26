"""Test :mod:`smarter.apps.core.journal.contract.models`."""

from http import HTTPStatus
from typing import get_args

from pydantic import ValidationError
from rest_framework.test import APIClient

from smarter.apps.backoffice.api.v1.contract.tests.mixins import OpenApiResponseMixin
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.journal.contract.models import (
    SAMJournalApiCommand,
    SAMJournalApiEntry,
    SAMJournalApiEntrySummary,
    SAMJournalApiEnvelope,
    SAMJournalApiErrorBody,
    SAMJournalApiErrorResponse,
    SAMJournalApiMetadata,
    SAMJournalApiOrmModel,
    SAMJournalApiResponse,
    SAMJournalApiThing,
)
from smarter.apps.core.journal.enum import (
    SCLIResponseMetadata,
    SmarterJournalApiResponseErrorKeys,
    SmarterJournalApiResponseKeys,
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.apps.core.journal.models import DOCUMENT_FIELDS, SAMJournal
from smarter.apps.core.journal.serializers import (
    SAMJournalMiniSerializer,
    SAMJournalSerializer,
)
from smarter.apps.core.journal.tests.choices import field_choices
from smarter.common.api import SmarterApiVersions
from smarter.lib import json
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.narrowing import json_object

KEY = "0123456789abcdef" * 4


def error_body(**kwargs) -> SAMJournalApiErrorBody:
    values = {
        "errorClass": "ValueError",
        "stacktrace": "Traceback ...",
        "description": "a description",
        "status": HTTPStatus.BAD_REQUEST,
        "args": "url=http://localhost:9357/",
        "cause": "Python Exception",
        "context": "thing=Guardrail, command=apply",
        "thing": "Guardrail",
        "command": "apply",
        **kwargs,
    }
    return SAMJournalApiErrorBody(**values)


class TestChoices(SmarterTestBase):
    """
    Test that the contract's Literals for a journal entry match the choices of the SAMJournal model.

    The Literals of ``thing`` and ``command`` are written out in the contract, so a choice that is added to the model
    must fail here until the contract has it. :func:`~smarter.apps.core.journal.tests.choices.field_choices` reads the
    model's choices.
    """

    def test_thing(self):
        choices = set(field_choices("thing"))
        self.assertEqual(set(get_args(SAMJournalApiThing)), choices)
        self.assertEqual(choices, {value for value, _ in SmarterJournalThings.choices()})

    def test_command(self):
        choices = set(field_choices("command"))
        self.assertEqual(set(get_args(SAMJournalApiCommand)), choices)
        self.assertEqual(choices, {value for value, _ in SmarterJournalCliCommands.choices()})


class TestEnvelope(SmarterTestBase):
    """
    Test the envelope that every journaled response has, and its metadata.

    The field names must be the keys that the journal's enumerations define, because the responses are built with those
    keys and validated with these models. The models are created directly, without a database.
    """

    def test_field_names_are_the_enum_keys(self):
        self.assertEqual(
            set(SAMJournalApiEnvelope.model_fields),
            {SmarterJournalApiResponseKeys.API, SmarterJournalApiResponseKeys.METADATA},
        )
        self.assertEqual(
            set(SAMJournalApiMetadata.model_fields),
            {SCLIResponseMetadata.COMMAND, SmarterJournalApiResponseKeys.THING, SCLIResponseMetadata.KEY},
        )

    def test_build(self):
        envelope = SAMJournalApiEnvelope.build(
            command=SmarterJournalCliCommands.APPLY, thing=SmarterJournalThings.GUARDRAIL
        )
        self.assertEqual(
            envelope.dump(), {"api": SmarterApiVersions.V1, "metadata": {"command": "apply", "thing": "Guardrail"}}
        )

    def test_build_without_command_or_thing(self):
        """Test that a missing command or thing is the string 'None', as the responses always returned it."""
        self.assertEqual(
            SAMJournalApiEnvelope.build(command=None, thing=None).dump()["metadata"],
            {"command": "None", "thing": "None"},
        )

    def test_key(self):
        metadata = SAMJournalApiMetadata(command="get", thing="Secret", key=KEY)
        self.assertEqual(metadata.model_dump()["key"], KEY)
        with self.assertRaises(ValidationError):
            SAMJournalApiMetadata(command="get", thing="Secret", key="not-a-key")


class TestErrorResponse(SmarterTestBase):
    """
    Test the body of a journaled error response, and how a note is added to its description.

    The stack trace is optional and the description may be null. ``with_note()`` returns a copy, so the error that is
    logged stays unchanged. The models are created directly, without a database.
    """

    def test_field_names_are_the_enum_keys(self):
        keys = {
            value
            for name, value in vars(SmarterJournalApiResponseErrorKeys).items()
            if not name.startswith("_") and isinstance(value, str)
        }
        self.assertEqual(set(SAMJournalApiErrorBody.model_fields), keys)

    def test_dump(self):
        error = json_object(SAMJournalApiErrorResponse(error=error_body()).dump()["error"])
        self.assertEqual(error["status"], 400)
        self.assertIs(type(error["status"]), int)
        self.assertEqual(error["stacktrace"], "Traceback ...")

    def test_dump_without_stack_trace(self):
        dumped = SAMJournalApiErrorResponse(error=error_body()).dump(include_stack_trace=False)
        error = json_object(dumped["error"])
        self.assertNotIn("stacktrace", error)
        self.assertEqual(error["description"], "a description")

    def test_description_may_be_null(self):
        error = json_object(SAMJournalApiErrorResponse(error=error_body(description=None)).dump()["error"])
        self.assertIsNone(error["description"])

    def test_with_note(self):
        """Test that with_note returns a copy whose description starts with the note."""
        response = SAMJournalApiErrorResponse(error=error_body())
        noted = response.with_note("Report this.")
        self.assertEqual(noted.error.description, "Report this. a description")
        self.assertEqual(response.error.description, "a description")

    def test_with_note_without_description(self):
        """Test that the note is the whole description of an error without one."""
        response = SAMJournalApiErrorResponse(error=error_body(description=None))
        self.assertEqual(response.with_note("Report this.").error.description, "Report this.")

    def test_with_no_note(self):
        """Test that no note leaves the description unchanged."""
        response = SAMJournalApiErrorResponse(error=error_body())
        self.assertEqual(response.with_note(None).dump(), response.dump())
        self.assertEqual(response.with_note("").dump(), response.dump())

    def test_response(self):
        """Test that a complete error response, with its envelope, validates."""
        body = {
            **SAMJournalApiErrorResponse(error=error_body()).dump(),
            **SAMJournalApiEnvelope.build(command="apply", thing="Guardrail").dump(),
        }
        response = SAMJournalApiResponse.model_validate(body)
        self.assertEqual(response.error.errorClass, "ValueError")  # type: ignore[union-attr]
        self.assertEqual(response.metadata.thing, "Guardrail")


class TestOrmModel(SmarterTestBase):
    """
    Test the contract's model of a journal entry's row, which reads its values from a Django instance.

    The model accepts only the known things and commands, and rejects any other value.
    """

    def test_from_model(self):
        journal = SAMJournal.objects.create_entry(
            thing=SmarterJournalThings.SECRET.value,
            command=SmarterJournalCliCommands.DESCRIBE.value,
            request={"url": "http://localhost:9357/"},
            response={"data": [1, "two", None]},
            status_code=HTTPStatus.OK,
        )
        self.addCleanup(journal.delete)
        model = SAMJournalApiOrmModel.from_model(journal)
        self.assertEqual(model.key, journal.key)
        self.assertIsNone(model.user)
        self.assertEqual(model.thing, "Secret")
        self.assertEqual(model.command, "describe")
        self.assertEqual(model.response, {"data": [1, "two", None]})
        self.assertEqual(model.status_code, 200)
        # the documents are stored in DOCUMENT_FIELDS, and read and written as request and response.
        concrete_fields = SAMJournal._meta.concrete_fields  # pylint: disable=protected-access
        columns = {field.attname.removesuffix("_id") for field in concrete_fields}
        row_fields = (columns - set(DOCUMENT_FIELDS)) | {"request", "response"}
        self.assertEqual(set(SAMJournalApiOrmModel.model_fields), row_fields)

    def test_forbids_other_values(self):
        values = {"key": KEY, "thing": "Secret", "command": "get", "request": {}, "response": {}, "status_code": 200}
        SAMJournalApiOrmModel(**values)
        for field, value in (("thing", "NotAThing"), ("command", "not_a_command"), ("key", "short")):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                SAMJournalApiOrmModel(**{**values, field: value})
        with self.assertRaises(ValidationError):
            # deliberately an unknown field, to test that the model forbids it
            SAMJournalApiOrmModel(**values, extra=True)  # type: ignore[call-arg]


class TestSAMJournalRestApiModels(OpenApiResponseMixin, TestAccountMixin):
    """
    Test that the journal's REST api returns what its contract and the OpenAPI document describe.

    The models are compared with the serializers' output, and the views' real responses are validated against the
    document. The class creates two entries, one of the account's admin and one of an anonymous request, because an
    anonymous entry has no user.
    """

    journal: SAMJournal
    anonymous: SAMJournal

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.journal = SAMJournal.objects.create_entry(
            user=cls.admin_user,
            thing=SmarterJournalThings.GUARDRAIL.value,
            command=SmarterJournalCliCommands.APPLY.value,
            request={"url": "http://localhost:9357/api/v1/cli/apply/"},
            response={"data": {"a": 1}},
            status_code=HTTPStatus.OK,
        )
        cls.anonymous = SAMJournal.objects.create_entry(
            user=None,
            thing=SmarterJournalThings.GUARDRAIL.value,
            command=SmarterJournalCliCommands.GET.value,
            request={},
            response={},
            status_code=HTTPStatus.UNAUTHORIZED,
        )

    @classmethod
    def tearDownClass(cls):
        SAMJournal.objects.filter(pk__in=[cls.journal.pk, cls.anonymous.pk]).delete()
        super().tearDownClass()

    def test_models_are_the_serializers_output(self):
        for journal in (self.journal, self.anonymous):
            with self.subTest(user=journal.user):
                self.assertEqual(
                    SAMJournalApiEntry.from_model(journal).model_dump(mode="json"),
                    json.loads(json.dumps(SAMJournalSerializer(journal).data)),
                )
                self.assertEqual(
                    SAMJournalApiEntrySummary.from_model(journal).model_dump(mode="json"),
                    json.loads(json.dumps(SAMJournalMiniSerializer(journal).data)),
                )

    def test_responses(self):
        client = APIClient()
        client.force_login(self.admin_user)
        response = client.get("/api/v1/journal/", {"search": self.journal.key, "ordering": "-createdAt"})
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
        self.assertValidResponse("/journal/", "get", response.json())
        self.assertEqual(response.json()["objects"][0]["key"], self.journal.key)
        response = client.get(f"/api/v1/journal/{self.journal.key}/")
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
        self.assertValidResponse("/journal/{key}/", "get", response.json())
        response = client.get(f"/api/v1/journal/{'0' * 64}/")
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        self.assertValidResponse("/journal/{key}/", "get", response.json(), HTTPStatus.NOT_FOUND)
