"""Test the account app's serializers, and which resources a user may delete."""

import copy
import importlib
from typing import Optional
from unittest.mock import patch

from django.test import RequestFactory

from smarter.apps.backoffice.guardrail.manifest.brokers.guardrail import (
    SAMGuardrailBroker,
)
from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.guardrail.serializers import GuardrailSerializer
from smarter.apps.backoffice.guardrail.tests.base_classes import GUARDRAIL_DEFAULTS
from smarter.apps.core.account.serializers import (
    AccountMiniSerializer,
    AccountSerializer,
    MetaDataWithOwnershipModelSerializer,
    UserMiniSerializer,
    UserProfileSerializer,
    UserSerializer,
    user_can_delete,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient, LLMClientGuardrails
from smarter.lib import logging
from smarter.lib.manifest.broker import SAMBrokerNotImplementedError

from .mixins import TestAccountMixin

logger = logging.getSmarterLogger(__name__)

SERIALIZER_MODULES = [
    "smarter.apps.backoffice.connection.serializers",
    "smarter.apps.backoffice.guardrail.serializers",
    "smarter.apps.backoffice.llmhost.serializers",
    "smarter.apps.backoffice.llmtool.serializers",
    "smarter.apps.backoffice.mcpclient.serializers",
    "smarter.apps.backoffice.orchestrator.serializers",
    "smarter.apps.backoffice.provider.serializers",
    "smarter.apps.backoffice.proxy.serializers",
    "smarter.apps.backoffice.storage.serializers",
    "smarter.apps.backoffice.vectorsearch.serializers",
    "smarter.apps.backoffice.vectorstore.serializers",
    "smarter.apps.core.drf.serializers.authtoken",
    "smarter.apps.core.secret.serializers",
    "smarter.apps.frontoffice.llmclient.serializers",
]


class TestSerializers(TestAccountMixin):
    """
    Test that an account and a user profile can be serialized.

    The rows are the test account's. The JSON itself is compared with the API contract's models in
    ``smarter.apps.core.account.contract.tests.test_models``.
    """

    def test_account_serializer(self):
        """AccountSerializer serializes an account to a dict."""
        serializer = AccountSerializer(self.account)
        data = serializer.data
        self.assertIsInstance(data, dict)

    def test_account_mini_serializer(self):
        """AccountMiniSerializer serializes an account to a dict."""
        serializer = AccountMiniSerializer(self.account)
        data = serializer.data
        self.assertIsInstance(data, dict)

    def test_user_profile_serializer(self):
        """UserProfileSerializer serializes a user profile to a dict."""
        serializer = UserProfileSerializer(self.user_profile)
        data = serializer.data
        self.assertIsInstance(data, dict)


class TestCanDelete(TestAccountMixin):
    """
    Test ``canDelete``, by which the web console shows or hides a resource's delete button.

    It is True if the user owns the resource and no other resource uses it. A page of a list checks the ownership of all
    its rows with one query, and creates no broker per row. The resource is a Guardrail of the admin user, and an
    LLMClient that uses it makes it undeletable. The Guardrail's broker is patched to prove that it isn't created, or to
    fail.
    """

    def setUp(self):
        super().setUp()
        self.guardrail = Guardrail.objects.create(
            name="test_serializers_can_delete", user_profile=self.user_profile, **copy.deepcopy(GUARDRAIL_DEFAULTS)
        )
        self.addCleanup(Guardrail.objects.filter(pk=self.guardrail.pk).delete)

    def can_delete(self, user) -> Optional[bool]:
        """Return the serialized ``canDelete`` of the Guardrail, for a request by ``user``."""
        request = RequestFactory().get("/")
        request.user = user
        return GuardrailSerializer(self.guardrail, context={"request": request}).data["canDelete"]

    def test_can_delete(self):
        """Test that an owner may delete a Guardrail that no LLMClient uses."""
        self.assertIs(self.can_delete(self.admin_user), True)

    def test_cannot_delete_with_dependencies(self):
        """Test that an owner may not delete a Guardrail that an LLMClient uses."""
        llmclient = LLMClient.objects.create(name="test_serializers_can_delete", user_profile=self.user_profile)
        self.addCleanup(llmclient.delete)
        LLMClientGuardrails.objects.create(llmclient=llmclient, guardrail=self.guardrail)
        self.assertIs(self.can_delete(self.admin_user), False)

    def test_cannot_delete_without_ownership(self):
        """Test that a user without ownership permission may not delete the Guardrail."""
        self.assertIs(self.can_delete(self.non_admin_user), False)

    def test_can_delete_without_request(self):
        """``canDelete`` is False if the serializer has no request."""
        self.assertIs(GuardrailSerializer(self.guardrail).data["canDelete"], False)

    def test_user_can_delete(self):
        """Test user_can_delete(), which the serializers and the api contract's models share."""
        self.assertIs(user_can_delete(self.guardrail, "Guardrail", self.admin_user), True)
        self.assertIs(user_can_delete(self.guardrail, "Guardrail", None), False)
        self.assertIs(user_can_delete(self.guardrail, "NotAKind", self.admin_user), False)
        self.assertIs(user_can_delete(self.guardrail, None, self.admin_user), False)

    def test_user_can_delete_with_owned_pks(self):
        """Test that user_can_delete() reads ownership from owned_pks, when a list's page gives it."""
        self.assertIs(
            user_can_delete(self.guardrail, "Guardrail", self.admin_user, owned_pks={self.guardrail.pk}), True
        )
        self.assertIs(user_can_delete(self.guardrail, "Guardrail", self.admin_user, owned_pks=set()), False)

    def test_page_asks_for_ownership_once(self):
        """Serializing a page queries the user's ownership once, with the same ``canDelete`` as for one row."""
        other = Guardrail.objects.create(
            name="test_serializers_can_delete_other",
            user_profile=self.non_admin_user_profile,
            **copy.deepcopy(GUARDRAIL_DEFAULTS),
        )
        self.addCleanup(Guardrail.objects.filter(pk=other.pk).delete)
        request = RequestFactory().get("/")
        request.user = self.non_admin_user
        with (
            patch("smarter.apps.core.account.serializers.user_can_delete", wraps=user_can_delete) as can_delete,
            patch.object(
                Guardrail.objects,
                "with_ownership_permission_for",
                wraps=Guardrail.objects.with_ownership_permission_for,
            ) as ownership,
        ):
            data = GuardrailSerializer([self.guardrail, other], many=True, context={"request": request}).data
        self.assertEqual(ownership.call_count, 1)
        self.assertEqual(can_delete.call_count, 2)
        for row, item in zip((self.guardrail, other), data):
            single = GuardrailSerializer(row, context={"request": request}).data["canDelete"]
            self.assertEqual(item["canDelete"], single, row.name)

    def test_user_can_delete_builds_no_broker(self):
        """``user_can_delete()`` uses the broker's class, so that a list page creates no broker per row."""
        with patch.object(SAMGuardrailBroker, "__init__", side_effect=AssertionError("a broker was built")):
            self.assertIs(user_can_delete(self.guardrail, "Guardrail", self.admin_user), True)

    def test_user_can_delete_when_dependents_fail(self):
        """Test that a resource whose dependents cannot be checked may not be deleted."""
        with patch.object(SAMGuardrailBroker, "has_dependents", side_effect=SAMBrokerNotImplementedError("no")):
            self.assertIs(user_can_delete(self.guardrail, "Guardrail", self.admin_user), False)

    def test_every_subclass_has_can_delete(self):
        """Test that every subclass of MetaDataWithOwnershipModelSerializer serializes can_delete."""
        for module in SERIALIZER_MODULES:
            importlib.import_module(module)
        subclasses, pending = [], list(MetaDataWithOwnershipModelSerializer.__subclasses__())
        while pending:
            subclass = pending.pop()
            subclasses.append(subclass)
            pending.extend(subclass.__subclasses__())
        self.assertGreater(len(subclasses), 10)
        for subclass in subclasses:
            # a serializer that others inherit from has their abstract model, and serializes no rows itself.
            if subclass.Meta.model._meta.abstract:
                continue
            with self.subTest(serializer=subclass.__name__):
                self.assertIn("can_delete", subclass().fields)


class TestUserSerializers(TestAccountMixin):
    """
    Test that an admin and an ordinary user can be serialized.

    Each of UserSerializer and UserMiniSerializer serializes both users of the test account to a dict.
    """

    def test_user_serializer_fields(self):
        serializer = UserSerializer(instance=self.admin_user)
        data = serializer.data
        self.assertIsInstance(data, dict)

        serializer = UserSerializer(instance=self.non_admin_user)
        data = serializer.data
        self.assertIsInstance(data, dict)

    def test_user_mini_serializer_fields(self):
        serializer = UserMiniSerializer(instance=self.admin_user)
        data = serializer.data
        self.assertIsInstance(data, dict)

        serializer = UserMiniSerializer(instance=self.non_admin_user)
        data = serializer.data
        self.assertIsInstance(data, dict)
