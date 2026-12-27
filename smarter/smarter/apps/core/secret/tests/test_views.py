"""
Test the Secret dashboard views: the React list page, its list, clone, delete and rename api, and the manifest detail page.

See :class:`smarter.tests.resource_views.ResourceViewsTestMixin`.
"""

from http import HTTPStatus

from django.test import Client
from django.urls import reverse

from smarter.apps.backoffice.connection.models import ApiConnection
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.core.account.tests.factories import mortal_user_factory
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.core.secret.api.web.urls import SecretApiWebReverseNames
from smarter.apps.core.secret.caching import (
    invalidate_all_cached_secrets_for_user_profile,
)
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.urls import SecretReverseNames
from smarter.tests.resource_views import (
    ResourceViewsTestMixin,
    resource_api_url,
)


class TestSecretViews(ResourceViewsTestMixin, TestAccountMixin):
    """
    Test the Secret pages of the web console, and the api that lists, clones, renames and deletes Secrets.

    :class:`~smarter.tests.resource_views.ResourceViewsTestMixin` provides the client and the checks that every kind of
    resource shares; :meth:`create_resource` gives it a Secret to work on. The class adds the rule that the manifest
    page's api never returns a Secret's value.
    """

    model = Secret
    reverse_names = SecretReverseNames
    web_reverse_names = SecretApiWebReverseNames
    id_kwarg = "secret_id"
    invalidate_cache = staticmethod(invalidate_all_cached_secrets_for_user_profile)
    resource_name_prefix = "test_secret_views"

    @classmethod
    def create_resource(cls, name: str) -> Secret:
        return Secret.objects.create(
            name=name, user_profile=cls.user_profile, encrypted_value=Secret.encrypt("test-secret-value")
        )

    def test_detail_hides_value(self):
        """Test that the resource api, from which the manifest page loads the secret, does not return its value."""
        response = self.client.get(resource_api_url(self.resource.record_locator))
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        self.assertIn(self.resource.name.encode(), response.content)
        self.assertNotIn(b"test-secret-value", response.content)

    def test_web_api_paths(self):
        """Test that the list page's endpoints are in the web console's api."""
        self.assertEqual(self.web_url("listview_all"), "/api/web/secret/listview/")
        self.assertEqual(self.web_url("listview", ownership_filter="owned"), "/api/web/secret/listview/owned/")
        self.assertEqual(self.web_id_url("clone", 1, new_name="x"), "/api/web/secret/clone/1/x/")
        self.assertEqual(self.web_id_url("rename", 1, new_name="x"), "/api/web/secret/rename/1/x/")
        self.assertEqual(self.web_id_url("delete", 1), "/api/web/secret/delete/1/")

    def test_clone(self):
        super().test_clone()

    def test_delete(self):
        super().test_delete()

    def test_rename(self):
        super().test_rename()

    def connection_that_uses(self, secret: Secret, user_profile: UserProfile, suffix: str) -> ApiConnection:
        """Create an ApiConnection whose API key is a Secret, and delete it after the test."""
        connection = ApiConnection.objects.create(
            name=f"{secret.name}_{suffix}",
            user_profile=user_profile,
            kind=SAMKinds.API_CONNECTION.value,
            base_url="https://api.example.com",
            api_key=secret,
        )
        self.addCleanup(ApiConnection.objects.filter(pk=connection.pk).delete)
        return connection

    def test_delete_a_secret_in_use(self):
        """A Secret that a connection uses isn't deleted, and neither is the connection, which would cascade."""
        secret = self.throwaway("in_use")
        assert isinstance(secret, Secret)
        connection = self.connection_that_uses(secret, self.user_profile, "connection")
        url = self.web_id_url("delete", secret.pk)
        data = self.post(url, status=HTTPStatus.BAD_REQUEST)
        self.assertIn(f"ApiConnection {connection.name}", data["error"])
        self.assertTrue(Secret.objects.filter(pk=secret.pk).exists())
        self.assertTrue(ApiConnection.objects.filter(pk=connection.pk).exists())

        # once nothing uses the Secret, it can be deleted.
        connection.delete()
        self.post(url)
        self.assertFalse(Secret.objects.filter(pk=secret.pk).exists())

    def test_delete_a_secret_in_use_by_another_account(self):
        """The refusal gives a user the number of another account's resources, not their names."""
        name = f"{self.resource_name_prefix}_other_account_{self.hash_suffix}"
        secret = Secret.objects.create(
            name=name, user_profile=self.non_admin_user_profile, encrypted_value=Secret.encrypt("test-secret-value")
        )
        self.addCleanup(Secret.objects.filter(pk=secret.pk).delete)
        connection = self.connection_that_uses(secret, smarter_cached_objects.smarter_admin_user_profile, "other")
        self.client.force_login(self.non_admin_user)
        data = self.post(self.web_id_url("delete", secret.pk), status=HTTPStatus.BAD_REQUEST)
        self.assertIn("1 in other accounts", data["error"])
        self.assertNotIn(connection.name, data["error"])
        self.assertTrue(Secret.objects.filter(pk=secret.pk).exists())


class TestSecretViewsRefusePlatformSecrets(TestAccountMixin):
    """
    Test that a user can't clone or open a Secret that they may not manage, such as one of the platform's.

    The platform's account owns the API keys of the built-in Providers. If a user could clone one, they would have a
    copy in their own account, and could give it to a resource that sends it to their own server. The clone API, and
    the resource API from which the manifest page loads a Secret, must therefore answer ``404``, as for a Secret that
    doesn't exist.

    ``setUpClass`` creates a Secret of the platform, a shared one of the test account's administrator, and a staff
    user. The tests request both Secrets as a regular user, the staff user and a superuser. The last two may clone the
    account's Secret, and only the superuser the platform's.
    """

    platform_value: str
    platform_secret: Secret
    account_secret: Secret
    staff_user: User
    staff_user_profile: UserProfile

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.platform_value = f"platform-secret-value-{cls.hash_suffix}"
        cls.platform_secret = Secret.objects.create(
            name=f"test_platform_secret_{cls.hash_suffix}",
            user_profile=smarter_cached_objects.smarter_admin_user_profile,
            encrypted_value=Secret.encrypt(cls.platform_value),
        )
        cls.account_secret = Secret.objects.create(
            sharing="shared",
            name=f"test_account_secret_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            encrypted_value=Secret.encrypt("account-secret-value"),
        )
        cls.staff_user, _, cls.staff_user_profile = mortal_user_factory(account=cls.account)
        cls.staff_user.is_staff = True
        cls.staff_user.save()

    @classmethod
    def tearDownClass(cls):
        Secret.objects.filter(name__startswith=f"test_platform_secret_{cls.hash_suffix}").delete()
        Secret.objects.filter(name__startswith=f"test_account_secret_{cls.hash_suffix}").delete()
        Secret.objects.filter(user_profile__account=cls.account).delete()
        # deleted directly: factory_account_teardown() would sweep every test account, also the class's own.
        cls.staff_user_profile.delete()
        cls.staff_user.delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.addCleanup(self.client.logout)

    def clone(self, user, secret: Secret, new_name: str):
        """POST to the clone api as ``user``, and return the response."""
        self.client.force_login(user)
        url = reverse(
            f"{SecretApiWebReverseNames.namespace}:{SecretApiWebReverseNames.clone}",
            kwargs={"secret_id": secret.pk, "new_name": new_name},
        )
        return self.client.post(url)

    def detail(self, user, secret: Secret):
        """GET ``secret`` from the resource api, from which its manifest page loads it, as ``user``; return the response."""
        self.client.force_login(user)
        return self.client.get(resource_api_url(secret.record_locator))

    def test_clone_refuses_a_platform_secret(self):
        """Neither a regular user nor a staff user may clone a platform Secret into their account."""
        for user in (self.non_admin_user, self.staff_user):
            with self.subTest(user=user.username):
                new_name = f"stolen_{user.pk}_{self.hash_suffix}"
                response = self.clone(user, self.platform_secret, new_name)
                self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND, response.content[:500])
                self.assertFalse(Secret.objects.filter(name=new_name).exists())
                self.assertNotIn(self.platform_value.encode(), response.content)

    def test_clone_refuses_a_colleagues_secret_for_a_regular_user(self):
        """A regular user may not clone a Secret that another user of their account owns."""
        new_name = f"colleague_copy_{self.hash_suffix}"
        response = self.clone(self.non_admin_user, self.account_secret, new_name)
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND, response.content[:500])
        self.assertFalse(Secret.objects.filter(name=new_name).exists())

    def test_clone_allows_staff_an_account_secret(self):
        """A staff user may clone a Secret that their account owns."""
        new_name = f"staff_copy_{self.hash_suffix}"
        self.addCleanup(Secret.objects.filter(name=new_name).delete)
        response = self.clone(self.staff_user, self.account_secret, new_name)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        self.assertTrue(Secret.objects.filter(name=new_name, user_profile=self.staff_user_profile).exists())

    def test_clone_allows_a_superuser_a_platform_secret(self):
        """A superuser may still clone any Secret, including a platform one."""
        new_name = f"superuser_copy_{self.hash_suffix}"
        self.addCleanup(Secret.objects.filter(name=new_name).delete)
        response = self.clone(self.admin_user, self.platform_secret, new_name)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])

    def test_detail_refuses_a_platform_secret(self):
        """Neither a regular user nor a staff user may read a platform Secret from the resource api."""
        for user in (self.non_admin_user, self.staff_user):
            with self.subTest(user=user.username):
                response = self.detail(user, self.platform_secret)
                self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND, response.content[:500])
                self.assertNotIn(self.platform_value.encode(), response.content)

    def test_detail_refuses_a_colleagues_secret_for_a_regular_user(self):
        """A regular user may not read a Secret that another user of their account owns from the resource api."""
        response = self.detail(self.non_admin_user, self.account_secret)
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND, response.content[:500])
