"""Test SAMOrchestratorBroker's not-found, not-ready and failure branches."""

import os
from unittest.mock import MagicMock, patch

from smarter.apps.backoffice.orchestrator.manifest.brokers.orchestrator import (
    SAMOrchestratorBroker,
    SAMOrchestratorBrokerError,
)
from smarter.apps.backoffice.orchestrator.manifest.models.orchestrator.model import (
    SAMOrchestrator,
)
from smarter.apps.backoffice.orchestrator.manifest.models.orchestrator.spec import (
    SAMOrchestratorHarnessConfig,
)
from smarter.apps.backoffice.orchestrator.models import (
    Orchestrator,
    OrchestratorHarness,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.tests.factories import mortal_user_factory
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.manifest.broker import SAMBrokerNotReadyError
from smarter.lib.unittest.broker_branches import BrokerBranchesTestMixin

HERE = os.path.abspath(os.path.dirname(__file__))


class TestOrchestratorBrokerBranches(BrokerBranchesTestMixin, TestAccountMixin):
    """Test the SAMOrchestratorBroker branches that the cli broker tests don't reach."""

    broker_class = SAMOrchestratorBroker
    error_class = SAMOrchestratorBrokerError
    resource_property = "orchestrator"
    model = Orchestrator
    manifest_path = os.path.join(HERE, "data", "orchestrator.yaml")

    def test_sync_harnesses_needs_a_manifest(self):
        """Sync_harnesses isn't ready without a manifest."""
        self.patch_property("manifest", None)
        with self.assertRaises(SAMBrokerNotReadyError):
            self.broker.sync_harnesses()

    def test_sync_harnesses_needs_a_saved_orchestrator(self):
        """Sync_harnesses needs an Orchestrator that has been saved."""
        self.patch_property("orchestrator", MagicMock(spec=Orchestrator, pk=None))
        with self.assertRaises(SAMOrchestratorBrokerError):
            self.broker.sync_harnesses()

    def test_sync_harnesses_needs_the_llmclients(self):
        """Sync_harnesses raises when a harness names an LLMClient that doesn't exist."""
        self.patch_property("orchestrator", MagicMock(spec=Orchestrator, pk=1))
        with self.assertRaises(SAMOrchestratorBrokerError):
            self.broker.sync_harnesses()

    def test_a_failed_first_apply_creates_nothing(self):
        """A new manifest whose harness names an LLMClient that doesn't exist leaves no Orchestrator behind."""
        orchestrators = Orchestrator.objects.filter(user_profile=self.broker.user_profile, name=self.broker.name)
        self.assertIsNone(self.broker.orchestrator)
        self.assertFalse(orchestrators.exists(), "reading the property creates no row")
        with self.assertRaises(SAMOrchestratorBrokerError):
            self.broker.apply(self.request)
        self.assertFalse(orchestrators.exists())
        self.assertIsNone(self.broker.orchestrator)

    def test_a_failed_apply_changes_nothing(self):
        """A manifest that can't be applied leaves an existing Orchestrator, and its harnesses, as they were."""
        orchestrator = Orchestrator.objects.create(
            user_profile=self.broker.user_profile, name=self.broker.name, description="before"
        )
        self.addCleanup(orchestrator.delete)
        with self.assertRaises(SAMOrchestratorBrokerError):
            self.broker.apply(self.request)
        orchestrator.refresh_from_db()
        self.assertEqual(orchestrator.description, "before")
        self.assertFalse(orchestrator.harnesses.exists())  # type: ignore[attr-defined]

    def test_the_manifests_values_are_not_logged(self):
        """The conversion of a manifest logs the names of the fields, and none of their values."""
        with patch(f"{SAMOrchestratorBroker.__module__}.logger") as logger:
            fields = self.broker.manifest_to_django_orm()
        logged = str(logger.method_calls)
        self.assertIn("description", logged)
        self.assertNotIn(fields["description"], logged)

    # -------------------------------------------------------------------------
    # harnesses in the owner's account tree, or in another account (ADR-037)
    # -------------------------------------------------------------------------
    def new_llmclient(self, user_profile, role: str) -> LLMClient:
        """An LLMClient of the profile, deleted after the test."""
        llmclient = LLMClient.objects.create(
            sharing="shared", name=f"test_harness_{role}_{self.hash_suffix}", user_profile=user_profile
        )
        self.addCleanup(llmclient.delete)
        return llmclient

    def as_owner(self, user_profile) -> SAMOrchestratorBroker:
        """The broker, applying as the profile, in its account."""
        self.patch_property("user", user_profile.user)
        self.patch_property("user_profile", user_profile)
        self.patch_property("account", user_profile.account)
        return self.broker

    def test_the_manifest_of_a_saved_orchestrator(self):
        """A broker without manifest data builds a manifest, not a dict, and keeps the keys that the user chose."""
        llmclient = self.new_llmclient(self.user_profile, "saved")
        annotations = {"my_team": "data_science"}
        config = {"max_tokens": 100, "utterances": ["snake_case text"]}
        orchestrator = Orchestrator.objects.create(
            user_profile=self.user_profile,
            name=f"test_saved_orchestrator_{self.hash_suffix}",
            description="saved",
            annotations=annotations,
        )
        self.addCleanup(orchestrator.delete)
        OrchestratorHarness.objects.create(orchestrator=orchestrator, llmclient=llmclient, config=config)

        broker = SAMOrchestratorBroker(request=self.request, user_profile=self.user_profile, name=orchestrator.name)
        self.assertEqual(broker.orchestrator, orchestrator)
        manifest = broker.manifest
        self.assertIsInstance(manifest, SAMOrchestrator)
        # the second read returns the manifest that the first one kept.
        self.assertIs(broker.manifest, manifest)

        described = broker.django_orm_to_manifest_dict()
        assert described is not None
        self.assertEqual(described["metadata"]["annotations"], annotations)
        harness = described["spec"]["config"]["harnesses"][0]
        self.assertEqual(harness["llmClientName"], llmclient.name)
        self.assertEqual(harness["config"], config)

    def test_harness_of_the_owners_account(self):
        """A harness without accountNumber names an LLMClient of the owner's account, and describes without one."""
        llmclient = self.new_llmclient(self.user_profile, "own")
        broker = self.as_owner(self.user_profile)
        harness = SAMOrchestratorHarnessConfig(llmClientName=llmclient.name)
        self.assertEqual(broker.resolve_harness_llmclient(harness), llmclient)
        self.assertIsNone(broker.harness_account_number(MagicMock(llmclient=llmclient)))
        with self.assertRaises(SAMOrchestratorBrokerError):
            broker.resolve_harness_llmclient(SAMOrchestratorHarnessConfig(llmClientName="no_such_llmclient"))

    def test_harness_of_another_account(self):
        """A harness may name another account's LLMClient, which the owner may read as a member of that account."""
        _, department, department_profile = mortal_user_factory()
        self.addCleanup(department.delete)
        llmclient = self.new_llmclient(department_profile, "department")
        harness = SAMOrchestratorHarnessConfig(llmClientName=llmclient.name, accountNumber=department.account_number)
        broker = self.as_owner(self.non_admin_user_profile)
        # not a member of the department: refused, as if it didn't exist.
        with self.assertRaisesRegex(SAMOrchestratorBrokerError, "or you may not read it"):
            broker.resolve_harness_llmclient(harness)

        membership = UserProfile.objects.create(
            user=self.non_admin_user, account=department, name=f"test_harness_member_{self.hash_suffix}"
        )
        self.addCleanup(UserProfile.objects.filter(pk=membership.pk).delete)
        self.assertEqual(broker.resolve_harness_llmclient(harness), llmclient)
        self.assertEqual(broker.harness_account_number(MagicMock(llmclient=llmclient)), department.account_number)
