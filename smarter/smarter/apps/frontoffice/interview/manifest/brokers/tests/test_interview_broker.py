# pylint: disable=wrong-import-position
"""Test SAMInterviewBroker."""

import os
from typing import Optional
from unittest.mock import patch

from django.db.models import Model

from smarter.apps.core.manifest.tests.test_broker_base import TestSAMBrokerBaseClass
from smarter.apps.frontoffice.catalog.manifest.brokers.catalog import SAMCatalogBroker
from smarter.apps.frontoffice.catalog.models import Catalog
from smarter.apps.frontoffice.catalog.tests.helpers import catalog_of
from smarter.apps.frontoffice.interview.manifest.brokers.interview import (
    SAMInterviewBroker,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.model import (
    SAMInterview,
)
from smarter.apps.frontoffice.interview.models import Interview
from smarter.apps.frontoffice.interview.tests.helpers import DATA_PATH
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib import json, logging
from smarter.lib.manifest.broker import (
    SAMBrokerDependenciesError,
    SAMBrokerError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
)
from smarter.lib.manifest.parsing import parse_manifest

logger = logging.getSmarterLogger(__name__)

INTERVIEW_NAME = "test_interview"


def references_of(interview: Interview) -> list[tuple[Optional[str], list[Model]]]:
    """Return the resources that an Interview uses, each kind with its rows as a list."""
    references: list[tuple[Optional[str], list[Model]]] = []
    for kind, rows in SAMInterviewBroker.references(interview):
        references.append((kind, list(rows)))
    return references


def cart_order_text() -> str:
    """Return the text of the Interview app's order whose items come from the Catalog test_catalog, as this test's."""
    with open(os.path.join(DATA_PATH, "cart_order.yaml"), encoding="utf-8") as f:
        text = f.read()
    text = text.replace("name: pizza_cart_order", f"name: {INTERVIEW_NAME}")
    return text


class TestSmarterInterviewBroker(TestSAMBrokerBaseClass):
    """Test the Smarter SAMInterviewBroker."""

    @classmethod
    def tearDownClass(cls):
        Interview.objects.filter(user_profile__account=cls.account).delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = self.get_data_full_filepath("interview.yaml")
        self.addCleanup(Interview.objects.filter(user_profile=self.user_profile).delete)

    @property
    def SAMBrokerClass(self) -> type[SAMInterviewBroker]:
        return SAMInterviewBroker

    @property
    def broker(self) -> SAMInterviewBroker:
        return super().broker  # type: ignore[return-value]

    def manifest_text(self) -> str:
        """Return the text of the test manifest."""
        with open(self.get_data_full_filepath("interview.yaml"), encoding="utf-8") as f:
            return f.read()

    def broker_for(self, manifest: str) -> SAMInterviewBroker:
        """Return a broker for a manifest's text."""
        return SAMInterviewBroker(request=self.request, manifest=parse_manifest(manifest))

    def interview(self) -> Interview:
        """Return the user's Interview."""
        return Interview.objects.get(user_profile=self.user_profile, name=INTERVIEW_NAME)

    def test_broker_initialization(self):
        """Test the broker's kind and model classes, and that it creates nothing lazily."""
        self.assertTrue(self.ready)
        self.assertEqual(self.broker.kind, "Interview")
        self.assertIs(self.broker.ORMModelClass, Interview)
        self.assertIsInstance(self.broker.manifest, SAMInterview)
        self.assertIsNone(self.broker.interview)

    def test_example_manifest(self):
        """Test that example_manifest() returns a valid quiz."""
        response = self.broker.example_manifest(self.request)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        manifest = SAMInterview(**json.loads(response.content)["data"])
        self.assertEqual(manifest.spec.mode, "quiz")

    def test_apply(self):
        """Test that apply() creates the Interview, and stores only the fields that the manifest sets."""
        response = self.broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        interview = self.interview()
        self.assertEqual((interview.mode, interview.start), ("quiz", "lists"))
        self.assertEqual(
            interview.quiz,
            {
                "passingScore": 70,
                "showAnswers": "atEnd",
                "maxAttempts": 3,
                "requireSignIn": True,
                "timeLimitMinutes": 20,
            },
        )
        self.assertEqual([step["name"] for step in interview.steps], ["lists", "lists_easier", "explain_loop"])
        self.assertEqual(
            interview.steps[2],
            {
                "name": "explain_loop",
                "type": "text",
                "prompt": "In your own words, what does a for loop do?",
                "rubric": "Says that it repeats code once for each item.",
                "points": 2,
            },
        )
        self.assertEqual(sorted(interview.tags_list), ["test"])

    def test_apply_refuses_a_loop(self):
        """Test that apply() refuses a manifest whose steps loop, and creates nothing."""
        manifest = self.manifest_text().replace("        - goTo: explain_loop", "        - goTo: lists")
        with self.assertRaisesRegex(Exception, "is a loop"):
            self.broker_for(manifest).apply(self.request, **self.kwargs)
        self.assertFalse(Interview.objects.filter(user_profile=self.user_profile, name=INTERVIEW_NAME).exists())

    def test_apply_unchanged_does_not_save(self):
        """Applying an unchanged manifest again leaves the row, its updated_at and its caches alone."""
        self.broker.apply(self.request, **self.kwargs)
        updated_at = self.interview().updated_at
        broker = self.broker_for(self.manifest_text())
        with (
            patch.object(Interview, "save", autospec=True) as save,
            patch.object(SAMInterviewBroker, "cache_invalidations") as cache_invalidations,
        ):
            response = broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        save.assert_not_called()
        cache_invalidations.assert_not_called()
        self.assertEqual(self.interview().updated_at, updated_at)

    def test_apply_changed_saves(self):
        """A changed step is saved, on the same row."""
        self.broker.apply(self.request, **self.kwargs)
        pk = self.interview().pk
        manifest = self.manifest_text().replace("points: 2", "points: 5")
        self.broker_for(manifest).apply(self.request, **self.kwargs)
        self.assertEqual(self.interview().pk, pk)
        self.assertEqual(self.interview().steps[2]["points"], 5)

    def test_apply_survey(self):
        """Test that a survey has no quiz rules, and starts with its first step."""
        manifest = self.manifest_text()
        start = manifest.index("  mode: quiz")
        end = manifest.index("  steps:")
        survey = manifest[:start] + "  mode: survey\n" + manifest[end:]
        survey = survey.replace('      correct: ["3"]\n', "").replace('      correct: ["[1, 2]"]\n', "")
        survey = survey.replace("      points: 1\n", "").replace("      points: 2\n", "")
        survey = survey.replace("      rubric: Says that it repeats code once for each item.\n", "")
        survey = survey.replace("        - when: correct\n          goTo: explain_loop\n", "")
        self.broker_for(survey).apply(self.request, **self.kwargs)
        interview = self.interview()
        self.assertEqual((interview.mode, interview.start, interview.quiz), ("survey", "", None))
        self.assertEqual(interview.quiz_settings, {})

    def test_describe(self):
        """Test that describe() round trips the manifest, with the sharing that apply chose."""
        self.broker.apply(self.request, **self.kwargs)
        response = self.broker_for(self.manifest_text()).describe(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        data = json.loads(response.content)["data"]
        described = SAMInterview(**data)
        applied = self.broker_for(self.manifest_text()).manifest
        assert applied is not None
        self.assertEqual(described.spec.sharing, "private")
        self.assertEqual(described.spec.model_dump(exclude={"sharing"}), applied.spec.model_dump(exclude={"sharing"}))
        self.assertEqual(data["status"]["dependencies"], [])

    def test_describe_not_found(self):
        """Test that describe() fails for an Interview that does not exist."""
        with self.assertRaises(SAMBrokerNotFoundError):
            self.broker.describe(self.request, **self.kwargs)

    def test_get(self):
        """Test that get() lists the user's Interviews, and filters by name."""
        self.broker.apply(self.request, **self.kwargs)
        response = self.broker.get(self.request)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        names = [item["name"] for item in json.loads(response.content)["data"]["data"]["items"]]
        self.assertIn(INTERVIEW_NAME, names)
        response = self.broker.get(self.request, name="no_such_interview")
        self.assertEqual(json.loads(response.content)["data"]["data"]["items"], [])

    def test_delete(self):
        """Test that delete() deletes the Interview."""
        self.broker.apply(self.request, **self.kwargs)
        response = self.broker_for(self.manifest_text()).delete(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.assertFalse(Interview.objects.filter(user_profile=self.user_profile, name=INTERVIEW_NAME).exists())
        with self.assertRaises(SAMBrokerNotFoundError):
            self.broker_for(self.manifest_text()).delete(self.request, **self.kwargs)

    def test_dependencies(self):
        """Test that the LLMClients that hold an Interview depend on it, and that it uses nothing."""
        self.broker.apply(self.request, **self.kwargs)
        interview = self.interview()
        self.assertEqual(self.broker_for(self.manifest_text()).dependencies(), [])
        self.assertFalse(SAMInterviewBroker.has_dependents(interview))
        self.assertEqual(references_of(interview), [("Catalog", [])])
        llmclient = LLMClient.objects.create(
            name=f"test_interview_{self.hash_suffix}", user_profile=self.user_profile, interview=interview
        )
        self.addCleanup(LLMClient.objects.filter(pk=llmclient.pk).delete)
        self.assertTrue(SAMInterviewBroker.has_dependents(interview))
        with self.assertRaises(SAMBrokerDependenciesError):
            self.broker_for(self.manifest_text()).delete(self.request, **self.kwargs)

    def test_an_order_from_a_catalog(self):
        """Test that order.catalog is resolved to the user's Catalog, which the order then uses, and protects."""
        catalog = catalog_of("test_catalog")
        catalog.user_profile = self.user_profile
        catalog.save()
        self.addCleanup(Catalog.objects.filter(pk=catalog.pk).delete)
        # the Interview is deleted before the Catalog, which it protects.
        self.addCleanup(Interview.objects.filter(user_profile=self.user_profile).delete)
        response = self.broker_for(cart_order_text()).apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        interview = self.interview()
        self.assertEqual((interview.catalog, interview.currency), (catalog, "CAD"))
        self.assertEqual(references_of(interview), [("Catalog", [catalog])])
        self.assertTrue(SAMCatalogBroker.has_dependents(catalog))
        response = self.broker_for(cart_order_text()).describe(self.request, **self.kwargs)
        described = SAMInterview(**json.loads(response.content)["data"])
        self.assertEqual(described.spec.order.catalog if described.spec.order else None, "test_catalog")

    def test_an_order_from_a_catalog_that_is_not_there(self):
        with self.assertRaisesRegex(SAMBrokerNotFoundError, "spec.order.catalog: Catalog test_catalog not found"):
            self.broker_for(cart_order_text()).apply(self.request, **self.kwargs)
        self.assertFalse(Interview.objects.filter(user_profile=self.user_profile, name=INTERVIEW_NAME).exists())

    def test_not_implemented(self):
        """Test that deploy, undeploy and prompt are not implemented, and that logs are empty."""
        for method in (self.broker.deploy, self.broker.undeploy, self.broker.prompt):
            with (
                self.subTest(method=method.__name__),
                self.assertRaises((SAMBrokerNotImplementedError, SAMBrokerError)),
            ):
                method(self.request, **self.kwargs)
        response = self.broker.logs(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
