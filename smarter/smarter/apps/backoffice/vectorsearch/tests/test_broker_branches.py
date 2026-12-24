"""Test SAMVectorsearchBroker's not-found, not-ready and failure branches."""

from smarter.apps.backoffice.vectorsearch.manifest.brokers.vectorsearch import (
    SAMVectorsearchBroker,
    SAMVectorsearchBrokerError,
)
from smarter.apps.backoffice.vectorsearch.models import Vectorsearch
from smarter.apps.backoffice.vectorstore.models import VectorstoreMeta
from smarter.apps.core.account.caching import get_cached_smarter_admin_user_profile
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.apps.core.account.tests.factories import mortal_user_factory
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.secret.models import Secret
from smarter.lib.unittest.broker_branches import BrokerBranchesTestMixin, api_test_data


class TestVectorsearchBrokerBranches(BrokerBranchesTestMixin, TestAccountMixin):
    """Test the SAMVectorsearchBroker branches that the cli broker tests don't reach."""

    broker_class = SAMVectorsearchBroker
    error_class = SAMVectorsearchBrokerError
    resource_property = "vectorsearch"
    model = Vectorsearch
    manifest_path = api_test_data("backoffice/vectorsearch", "vectorsearch.yaml")

    def test_resolve_vectorstore_not_found(self):
        """An unknown Vectorstore name raises the broker's error."""
        with self.assertRaises(SAMVectorsearchBrokerError):
            self.broker.resolve_vectorstore(f"no_such_vectorstore_{self.hash_suffix}")

    def test_resolve_auth_secret(self):
        """No secret name resolves to None, and an unknown one raises the broker's error."""
        self.assertIsNone(self.broker.resolve_auth_secret(None))
        with self.assertRaises(SAMVectorsearchBrokerError):
            self.broker.resolve_auth_secret(f"no_such_secret_{self.hash_suffix}")

    def vectorstore(self, user_profile: UserProfile, name: str) -> VectorstoreMeta:
        """A Vectorstore that the test deletes afterwards."""
        vectorstore = VectorstoreMeta.objects.create(name=name, user_profile=user_profile)
        self.addCleanup(VectorstoreMeta.objects.filter(pk=vectorstore.pk).delete)
        return vectorstore

    def other_account_profile(self) -> UserProfile:
        """A profile in an account of its own, which shares nothing, deleted afterwards."""
        other_user, other_account, other_profile = mortal_user_factory()
        self.addCleanup(Account.objects.filter(pk=other_account.pk).delete)
        self.addCleanup(User.objects.filter(pk=other_user.pk).delete)
        self.addCleanup(UserProfile.objects.filter(pk=other_profile.pk).delete)
        return other_profile

    def test_resolve_vectorstore_of_the_platform(self):
        """A Vectorstore of the Smarter admin, which a superuser applies, is shared with every account."""
        name = f"platform_vectorstore_{self.hash_suffix}"
        platform_vectorstore = self.vectorstore(get_cached_smarter_admin_user_profile(), name)
        self.assertEqual(self.broker.resolve_vectorstore(name), platform_vectorstore)

    def test_resolve_vectorstore_not_shared(self):
        """Another account's Vectorstore, which it doesn't share, is not found."""
        name = f"private_vectorstore_{self.hash_suffix}"
        self.vectorstore(self.other_account_profile(), name)
        with self.assertRaisesRegex(SAMVectorsearchBrokerError, "not found, or not shared"):
            self.broker.resolve_vectorstore(name)

    def test_resolve_auth_secret_of_another_account(self):
        """Another account's Secret is never found, not even the platform's."""
        name = f"auth_secret_{self.hash_suffix}"
        for owner in (self.other_account_profile(), get_cached_smarter_admin_user_profile()):
            secret = Secret.objects.create(user_profile=owner, name=name, encrypted_value=Secret.encrypt("v"))
            self.addCleanup(Secret.objects.filter(pk=secret.pk).delete)
        with self.assertRaisesRegex(SAMVectorsearchBrokerError, "not yours to use"):
            self.broker.resolve_auth_secret(name)
