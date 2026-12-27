"""Test ``MetaDataWithOwnershipModel.sharing``, which decides who may see a resource that a user owns."""

from http import HTTPStatus
from typing import get_args

from django.apps import apps
from django.contrib.auth.models import AnonymousUser
from django.http import Http404
from rest_framework.test import APIClient
from smarter_types import SAMKinds

from smarter.apps.backoffice.api.v1.cli.brokers import Brokers
from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.orchestrator.models import (
    Orchestrator,
    OrchestratorHarness,
)
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.vectorsearch.models import Vectorsearch
from smarter.apps.backoffice.vectorstore.models import VectorstoreMeta
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.account.models import (
    MetaDataWithOwnershipModel,
    User,
    UserProfile,
)
from smarter.apps.core.account.views.shortcuts import get_visible_or_404
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.journal.tests.base_classes import TestJournalQueuedTasksMixin
from smarter.apps.core.secret.models import Secret
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.manifest.enum import SAMSharing
from smarter.lib.typing import required

from .factories import mortal_user_factory
from .mixins import TestAccountMixin

PRIVATE = MetaDataWithOwnershipModel.SharingChoices.PRIVATE
SHARED = MetaDataWithOwnershipModel.SharingChoices.SHARED

NOT_SHARED = {Prompt, SmarterAuthToken}
"""The models with an owner whose rows have no sharing: chat sessions and api keys."""

KINDS_NOT_SHARED = {
    SAMKinds.ACCOUNT.value,
    SAMKinds.AUTH_TOKEN_V2.value,
    SAMKinds.AUTH_TOKEN.value,
    SAMKinds.BUDGET.value,
    SAMKinds.PROMPT.value,
    SAMKinds.USER.value,
}
"""The kinds whose manifests have no sharing."""


class TestSharingOfEveryKind(TestAccountMixin):
    """
    Test that every kind of resource that has an owner has a ``sharing``, in its model and in its manifest.

    The tests go through the installed models and kinds, so a new kind without it fails here.
    """

    def test_models(self):
        owned = [model for model in apps.get_models() if issubclass(model, MetaDataWithOwnershipModel)]
        self.assertGreater(len(owned), len(NOT_SHARED))
        for model in owned:
            with self.subTest(model=model.__name__):
                field_names = [field.name for field in model._meta.get_fields()]
                self.assertEqual("sharing" in field_names, model not in NOT_SHARED)

    def test_manifests(self):
        """A kind's manifest has spec.sharing, unless a user doesn't own it or its rows can't be shared."""
        for kind in Brokers.all_brokers():
            broker_class = required(Brokers.get_broker(kind), kind)
            manifest_class = required(broker_class._pydantic_model, kind)
            spec_class = manifest_class.model_fields["spec"].annotation
            with self.subTest(kind=kind):
                has_sharing = "sharing" in spec_class.model_fields  # type: ignore[union-attr]
                self.assertEqual(has_sharing, kind not in KINDS_NOT_SHARED)

    def test_values(self):
        """The manifest's values are the model's."""
        self.assertEqual(list(get_args(SAMSharing)), MetaDataWithOwnershipModel.SharingChoices.values)


class TestSharing(TestAccountMixin, TestJournalQueuedTasksMixin):
    """
    Test who sees and manages a private resource, and one that is shared with the account.

    A new resource is private: only its owner and superusers see it. Once shared, the account's users see it and its
    administrators manage it. The class creates two more users of the test account, the owner and an account admin, and
    :meth:`guardrail` creates a resource of the owner.

    The cli API's responses are journaled, and the journal queues each entry as a task. The journal's tasks are patched
    for the class, so that no worker writes an entry for a user whom :meth:`tearDownClass` is deleting.
    """

    owner: User
    owner_profile: UserProfile
    account_admin: User

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.owner, _, cls.owner_profile = mortal_user_factory(account=cls.account)
        cls.account_admin, _, admin_profile = mortal_user_factory(account=cls.account)
        admin_profile.is_account_admin = True
        admin_profile.save()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.owner.delete()
            cls.account_admin.delete()
        finally:
            super().tearDownClass()

    def guardrail(self, **kwargs) -> Guardrail:
        """Create a Guardrail that the owner owns, and that is deleted after the test."""
        kwargs.setdefault("user_profile", self.owner_profile)
        kwargs.setdefault("name", f"test_sharing_{self.hash_suffix}")
        retval = Guardrail.objects.create(**kwargs)
        self.addCleanup(Guardrail.objects.filter(pk=retval.pk).delete)
        return retval

    def readable_by(self, resource: Guardrail, user: User) -> bool:
        return Guardrail.objects.with_read_permission_for(user).filter(pk=resource.pk).exists()

    def manageable_by(self, resource: Guardrail, user: User) -> bool:
        return Guardrail.objects.with_ownership_permission_for(user).filter(pk=resource.pk).exists()

    def test_a_new_resource_is_private(self):
        """Only its owner and superusers see it: not a colleague, nor their account's administrator."""
        guardrail = self.guardrail()
        self.assertEqual(guardrail.sharing, PRIVATE)
        self.assertTrue(self.admin_user.is_superuser)
        cases = {self.owner: True, self.admin_user: True, self.non_admin_user: False, self.account_admin: False}
        for user, expected in cases.items():
            with self.subTest(user=user.pk):
                self.assertEqual(self.readable_by(guardrail, user), expected)
                self.assertEqual(self.manageable_by(guardrail, user), expected)

    def test_shared(self):
        """The account's members see it, and its administrators manage it."""
        guardrail = self.guardrail(sharing=SHARED)
        cases = {self.owner: True, self.admin_user: True, self.non_admin_user: False, self.account_admin: True}
        for user, manageable in cases.items():
            with self.subTest(user=user.pk):
                self.assertTrue(self.readable_by(guardrail, user))
                self.assertEqual(self.manageable_by(guardrail, user), manageable)

    def test_saving_keeps_the_sharing(self):
        guardrail = self.guardrail(sharing=SHARED)
        guardrail.description = "changed"
        guardrail.save()
        guardrail.refresh_from_db()
        self.assertEqual(guardrail.sharing, SHARED)

    def test_an_empty_sharing_is_private(self):
        """A row that was written without ``save()`` has no sharing, and is private."""
        guardrail = self.guardrail(sharing=SHARED)
        Guardrail.objects.filter(pk=guardrail.pk).update(sharing="")
        self.assertFalse(self.readable_by(guardrail, self.non_admin_user))
        self.assertTrue(self.readable_by(guardrail, self.owner))

    def test_the_smarter_accounts_resources_are_shared(self):
        guardrail = self.guardrail(user_profile=smarter_cached_objects.smarter_admin_user_profile)
        self.assertEqual(guardrail.sharing, SHARED)
        self.assertTrue(self.readable_by(guardrail, self.non_admin_user))

    def test_a_clone_is_private(self):
        guardrail = self.guardrail(sharing=SHARED)
        clone = guardrail.clone(
            new_name=f"test_sharing_clone_{self.hash_suffix}", user_profile=self.non_admin_user_profile
        )
        self.addCleanup(Guardrail.objects.filter(pk=clone.pk).delete)
        self.assertEqual(clone.sharing, PRIVATE)

    def test_a_shared_secret(self):
        """Its owner's administrator manages it, and a colleague may use it, but not read it."""
        secret = Secret.objects.create(
            name=f"test_sharing_{self.hash_suffix}",
            user_profile=self.owner_profile,
            encrypted_value=Secret.encrypt("test"),
        )
        self.addCleanup(Secret.objects.filter(pk=secret.pk).delete)
        rows = Secret.objects.filter(pk=secret.pk)
        self.assertFalse(rows.with_read_permission_for(self.account_admin).exists())  # type: ignore[attr-defined]
        self.assertFalse(rows.with_use_permission_for(self.non_admin_user).exists())  # type: ignore[attr-defined]

        rows.update(sharing=SHARED)
        self.assertTrue(rows.with_read_permission_for(self.account_admin).exists())  # type: ignore[attr-defined]
        self.assertTrue(rows.with_use_permission_for(self.non_admin_user).exists())  # type: ignore[attr-defined]
        self.assertFalse(rows.with_read_permission_for(self.non_admin_user).exists())  # type: ignore[attr-defined]

    def test_get_visible_or_404(self):
        """The response for another user's private resource is the same as for one that doesn't exist."""
        guardrail = self.guardrail()
        self.assertEqual(get_visible_or_404(Guardrail, self.owner, pk=guardrail.pk), guardrail)
        for user in (self.account_admin, self.non_admin_user, AnonymousUser()):
            with self.subTest(user=user.pk), self.assertRaises(Http404):
                get_visible_or_404(Guardrail, user, pk=guardrail.pk)
        Guardrail.objects.filter(pk=guardrail.pk).update(sharing=SHARED)
        self.assertEqual(get_visible_or_404(Guardrail, self.account_admin, pk=guardrail.pk), guardrail)

    def test_is_visible_to(self):
        """A resource that was found by its account is checked against the user."""
        guardrail = self.guardrail()
        cases = {self.owner: True, self.admin_user: True, self.non_admin_user: False, self.account_admin: False}
        for user, expected in cases.items():
            with self.subTest(user=user.pk):
                self.assertEqual(guardrail.is_visible_to(user), expected)
        self.assertFalse(guardrail.is_visible_to(AnonymousUser()))

        guardrail.sharing = SHARED
        guardrail.save()
        self.assertTrue(guardrail.is_visible_to(self.non_admin_user))
        self.assertTrue(guardrail.is_visible_to(AnonymousUser()))

    def test_plugins_of_the_same_name(self):
        """A user's own plugin takes precedence over a colleague's, and a colleague's private plugin isn't found."""
        name = f"test_sharing_{self.hash_suffix}"
        colleagues = PluginMeta.objects.create(
            name=name, plugin_class="static", version="1.0.0", user_profile=self.owner_profile
        )
        self.addCleanup(PluginMeta.objects.filter(pk=colleagues.pk).delete)
        self.assertIsNone(PluginMeta.find_in_account(self.non_admin_user_profile, name))

        colleagues.sharing = SHARED
        colleagues.save()
        self.assertEqual(PluginMeta.find_in_account(self.non_admin_user_profile, name), colleagues)

        own = PluginMeta.objects.create(
            name=name, plugin_class="static", version="1.0.0", user_profile=self.non_admin_user_profile
        )
        self.addCleanup(PluginMeta.objects.filter(pk=own.pk).delete)
        self.assertEqual(PluginMeta.find_in_account(self.non_admin_user_profile, name), own)
        self.assertEqual(PluginMeta.find_in_account(self.owner_profile, name), colleagues)

    def test_the_cli_api_shows_what_is_shared(self):
        """``describe`` and ``get`` return a colleague's resource only after it is shared."""
        name = f"test_sharing_{self.hash_suffix}"
        owned = {"name": name, "user_profile": self.owner_profile}
        vectorstore = VectorstoreMeta.objects.create(**owned)
        self.addCleanup(VectorstoreMeta.objects.filter(pk=vectorstore.pk).delete)
        resources = {
            SAMKinds.LLM_CLIENT.value: LLMClient.objects.create(**owned),
            SAMKinds.ORCHESTRATOR.value: Orchestrator.objects.create(**owned),
            SAMKinds.VECTORSEARCH.value: Vectorsearch.objects.create(**owned, vectorstore=vectorstore),
        }
        # an Orchestrator without a harness can't be described: its manifest requires one.
        OrchestratorHarness.objects.create(
            orchestrator=resources[SAMKinds.ORCHESTRATOR.value], llmclient=resources[SAMKinds.LLM_CLIENT.value]
        )
        admin_profile = UserProfile.objects.get(user=self.account_admin)
        token, key = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user=self.account_admin, user_profile=admin_profile, name=name, description="For unit testing."
        )
        self.addCleanup(SmarterAuthToken.objects.filter(pk=token.pk).delete)
        client = APIClient(HTTP_AUTHORIZATION=f"Token {key}")

        for kind, resource in resources.items():
            self.addCleanup(type(resource).objects.filter(pk=resource.pk).delete)
            for sharing, status in ((PRIVATE, HTTPStatus.NOT_FOUND), (SHARED, HTTPStatus.OK)):
                resource.sharing = sharing
                resource.save()
                with self.subTest(kind=kind, sharing=sharing):
                    described = client.post(f"/api/v1/cli/describe/{kind}/?name={name}")
                    self.assertEqual(described.status_code, status, described.content[-500:])
                    listed = client.post(f"/api/v1/cli/get/{kind}/")
                    self.assertEqual(listed.status_code, HTTPStatus.OK, listed.content[-500:])
                    self.assertEqual(name in listed.content.decode(), sharing == SHARED)
