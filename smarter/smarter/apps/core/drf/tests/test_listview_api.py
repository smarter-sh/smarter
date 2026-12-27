"""Test the API of the web console's API key list, :mod:`smarter.apps.core.drf.views.listview.api`."""

import uuid
from datetime import timedelta
from functools import partial
from http import HTTPStatus

from django.contrib.sessions.middleware import SessionMiddleware
from django.db import IntegrityError
from django.test import Client, RequestFactory
from django.urls import reverse
from django.utils import timezone

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.drf.api.web.urls import AuthTokenApiWebReverseNames as WebNames
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.drf.views.listview.api import (
    SORT_FIELDS,
    AuthTokenListApiCloneView,
    AuthTokenListApiDeleteView,
    AuthTokenListApiRenameView,
)
from smarter.apps.core.platform.api.token_authentication import (
    SmarterTokenAuthentication,
)
from smarter.lib import json
from smarter.lib.unittest.error_responses import assert_reports_errors, raising


class TestAuthTokenListApi(TestAccountMixin):
    """
    Test the API with which the web console lists, clones, renames and deletes API keys.

    The API identifies a key by its ``key_id``, because the primary key is the digest of its token, which is never sent.
    The list can be searched, sorted by every column, filtered by tag, and read a page at a time. A client's error is a
    400 with a message, an unknown key a 404, and any other failure a 500 without the exception's text.

    :meth:`setUp` creates a key of the account's admin and signs them in. The tests send requests to the urls, or call a
    view with :meth:`call` for cases that no url can produce, such as a missing id.
    """

    def setUp(self):
        super().setUp()
        self.token, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=self.user_profile, name="test_listview_api_token", user=self.admin_user, description="test"
        )
        self.addCleanup(
            SmarterAuthToken.objects.filter(user_profile=self.user_profile, name__startswith="test_listview_api").delete
        )
        self.client = Client()
        self.client.force_login(self.admin_user)
        self.addCleanup(self.client.logout)
        self.factory = RequestFactory()
        self.token_id = self.token.key_id

    def call(self, view_class, **kwargs):
        """
        Call a view directly, as the admin user.

        :param view_class: The view.
        :param kwargs: The url parameters that the view reads. Any may be left out.
        :returns: The response, and its body as JSON.
        """
        request = self.factory.post("/", HTTP_HOST="localhost:9357")
        SessionMiddleware(lambda r: None).process_request(request)  # type: ignore[arg-type]
        request.user = self.admin_user
        response = view_class.as_view()(request, **kwargs)
        return response, json.loads(response.content)

    def test_web_api_paths(self):
        """Test that the list page's endpoints are under ``/api/web/authtoken/``."""
        key_id = uuid.UUID(int=1)

        def web_url(name: str, **kwargs) -> str:
            return reverse(f"{WebNames.namespace}:{name}", kwargs=kwargs or None)

        self.assertEqual(web_url(WebNames.listview_all), "/api/web/authtoken/listview/")
        self.assertEqual(web_url(WebNames.listview, ownership_filter="owned"), "/api/web/authtoken/listview/owned/")
        self.assertEqual(
            web_url(WebNames.clone, authtoken_id=key_id, new_name="x"), f"/api/web/authtoken/clone/{key_id}/x/"
        )
        self.assertEqual(
            web_url(WebNames.rename, authtoken_id=key_id, new_name="x"), f"/api/web/authtoken/rename/{key_id}/x/"
        )
        self.assertEqual(web_url(WebNames.delete, authtoken_id=key_id), f"/api/web/authtoken/delete/{key_id}/")

    def test_list(self):
        """Test that the list has the user's key without a filter, and with the ``owned`` and ``all`` filters."""
        for name, kwargs in (
            (WebNames.listview_all, {}),
            (WebNames.listview, {"ownership_filter": "owned"}),
            (WebNames.listview, {"ownership_filter": "shared"}),
            (WebNames.listview, {"ownership_filter": "all"}),
        ):
            with self.subTest(kwargs=kwargs):
                url = reverse(f"{WebNames.namespace}:{name}", kwargs=kwargs)
                response = self.client.post(f"{url}?invalidate_cache=true&page_size=100")
                self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
                data = response.json()
                self.assertEqual(set(data.keys()), {"user", "admin", "objects", "pagination"})
                if kwargs.get("ownership_filter") != "shared":
                    self.assertIn(self.token.name, [obj["name"] for obj in data["objects"]])

    def test_list_search_and_pages(self):
        """Test that a search covers all of the user's keys, and that the response describes the page."""
        for index in range(3):
            SmarterAuthToken.objects.create(  # type: ignore[misc]
                user_profile=self.user_profile,
                name=f"test_listview_api_page_{index}",
                user=self.admin_user,
                description="test",
            )
        url = reverse(f"{WebNames.namespace}:{WebNames.listview}", kwargs={"ownership_filter": "owned"})

        data = self.client.post(f"{url}?invalidate_cache=true&search=listview_api_PAGE&page_size=2&page=2").json()
        self.assertEqual(
            data["pagination"],
            {
                "page": 2,
                "pageSize": 2,
                "numPages": 2,
                "count": 3,
                "search": "listview_api_PAGE",
                "ordering": "",
                "sortFields": sorted(SORT_FIELDS),
                "filter": "",
                "filters": [],
                "tags": [],
                "annotations": [],
                "annotationError": "",
            },
        )
        self.assertEqual(len(data["objects"]), 1)
        self.assertTrue(data["objects"][0]["name"].startswith("test_listview_api_page_"))

        data = self.client.post(f"{url}?search=no_such_token").json()
        self.assertEqual((data["objects"], data["pagination"]["count"]), ([], 0))

        # sorted by name, descending, the first page holds the last two tokens, so the second
        # page holds the first.
        data = self.client.post(f"{url}?search=listview_api_page&ordering=-name&page_size=2&page=2").json()
        self.assertEqual(data["pagination"]["ordering"], "-name")
        self.assertEqual([obj["name"] for obj in data["objects"]], ["test_listview_api_page_0"])

    def test_sort_by_every_column(self):
        """Test that the list sorts by its columns in both directions, and that a change of tags updates the list."""
        self.assertEqual(
            set(SORT_FIELDS),
            {
                "name",
                "description",
                "createdAt",
                "updatedAt",
                "owner",
                "tags",
                "resourceScope",
                "isActive",
                "lastUsedAt",
                "expiresAt",
            },
        )
        now = timezone.now()
        early, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=self.user_profile,
            name="test_listview_api_sort_a",
            user=self.admin_user,
            tags=["alpha", "zeta"],
            expiry=timedelta(days=1),
        )
        late, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=self.user_profile,
            name="test_listview_api_sort_b",
            user=self.admin_user,
            tags=["beta"],
            expiry=timedelta(days=9),
            resource_scope=self.token.record_locator,
        )
        SmarterAuthToken.objects.filter(pk=early.pk).update(last_used_at=now - timedelta(hours=2), is_active=False)
        SmarterAuthToken.objects.filter(pk=late.pk).update(last_used_at=now - timedelta(hours=1))
        url = reverse(f"{WebNames.namespace}:{WebNames.listview}", kwargs={"ownership_filter": "owned"})
        for column in ("tags", "expiresAt", "lastUsedAt", "isActive", "resourceScope"):
            with self.subTest(column=column):
                ascending = self.client.post(f"{url}?invalidate_cache=true&search=listview_api_sort&ordering={column}")
                descending = self.client.post(
                    f"{url}?invalidate_cache=true&search=listview_api_sort&ordering=-{column}"
                )
                ascending_names = [obj["name"] for obj in ascending.json()["objects"]]
                descending_names = [obj["name"] for obj in descending.json()["objects"]]
                self.assertEqual(ascending.json()["pagination"]["ordering"], column)
                self.assertEqual(ascending_names, list(reversed(descending_names)))
                self.assertEqual(len(ascending_names), 2)
        # a key with two tags is listed once, and the tag filter finds it by either.
        for tag, expected in (("alpha", [early.name]), ("zeta", [early.name]), ("beta", [late.name])):
            data = self.client.post(f"{url}?invalidate_cache=true&search=listview_api_sort&tag={tag}").json()
            self.assertEqual([obj["name"] for obj in data["objects"]], expected)
        # changing a key's tags makes the cached page stale.
        late.tags.add("zeta")
        data = self.client.post(f"{url}?search=listview_api_sort&tag=zeta").json()
        self.assertEqual(len(data["objects"]), 2)
        late.tags.remove("zeta")
        data = self.client.post(f"{url}?invalidate_cache=true&search=listview_api_sort_b").json()
        item = data["objects"][0]
        self.assertEqual(item["resourceScope"], self.token.record_locator)
        self.assertEqual(item["tags"], ["beta"])
        self.assertIsNotNone(item["expiresAt"])
        self.assertIsNotNone(item["lastUsedAt"])

    def test_clone(self):
        response, data = self.call(
            AuthTokenListApiCloneView, authtoken_id=self.token_id, new_name="test_listview_api_clone"
        )
        self.assertEqual(response.status_code, HTTPStatus.OK, data)
        self.assertEqual(data["name"], "test_listview_api_clone")
        self.assertTrue(
            SmarterAuthToken.objects.filter(user_profile=self.user_profile, name="test_listview_api_clone").exists()
        )

    def test_clone_returns_a_token_that_works(self):
        """The response has the clone's token, with which its owner can sign in, and which no list contains."""
        response, data = self.call(
            AuthTokenListApiCloneView, authtoken_id=self.token_id, new_name="test_listview_api_cloned"
        )
        self.assertEqual(response.status_code, HTTPStatus.OK)
        user, api_key = SmarterTokenAuthentication().authenticate_credentials(data["token"].encode())
        self.assertEqual(user, self.user_profile.user)
        self.assertEqual(str(api_key.key_id), data["id"])

        url = reverse(f"{WebNames.namespace}:{WebNames.listview_all}")
        listed = self.client.post(f"{url}?invalidate_cache=true&search=test_listview_api_cloned")
        self.assertEqual(len(listed.json()["objects"]), 1)
        self.assertNotIn(data["token"], listed.content.decode())

    def test_rename(self):
        response, data = self.call(
            AuthTokenListApiRenameView, authtoken_id=self.token_id, new_name="test_listview_api_renamed"
        )
        self.assertEqual(response.status_code, HTTPStatus.OK, data)
        self.token.refresh_from_db()
        self.assertEqual(self.token.name, "test_listview_api_renamed")

    def test_delete(self):
        response, data = self.call(AuthTokenListApiDeleteView, authtoken_id=self.token_id)
        self.assertEqual(response.status_code, HTTPStatus.OK, data)
        self.assertFalse(SmarterAuthToken.objects.filter(key_id=self.token_id).exists())

    def test_missing_arguments(self):
        """Test that a missing id or a missing name is a 400."""
        for view_class, kwargs, status in (
            (AuthTokenListApiCloneView, {}, HTTPStatus.BAD_REQUEST),
            (AuthTokenListApiRenameView, {"authtoken_id": self.token_id}, HTTPStatus.BAD_REQUEST),
            (AuthTokenListApiDeleteView, {}, HTTPStatus.BAD_REQUEST),
        ):
            with self.subTest(view=view_class.__name__, kwargs=kwargs):
                response, _ = self.call(view_class, **kwargs)
                self.assertEqual(response.status_code, status)

    def test_urls(self):
        """Test that a key can be cloned and renamed by the urls that have its ``key_id``."""
        url = reverse(
            f"{WebNames.namespace}:{WebNames.clone}",
            args=[self.token_id, "test_listview_api_url_clone"],
        )
        response = self.client.post(url)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
        self.assertEqual(response.json()["name"], "test_listview_api_url_clone")
        url = reverse(
            f"{WebNames.namespace}:{WebNames.rename}",
            args=[self.token_id, "test_listview_api_url_renamed"],
        )
        self.assertEqual(self.client.post(url).status_code, HTTPStatus.OK)
        self.token.refresh_from_db()
        self.assertEqual(self.token.name, "test_listview_api_url_renamed")

    def test_not_found(self):
        for view_class, kwargs in (
            (AuthTokenListApiCloneView, {"authtoken_id": uuid.uuid4(), "new_name": "x"}),
            (AuthTokenListApiRenameView, {"authtoken_id": uuid.uuid4(), "new_name": "x"}),
            (AuthTokenListApiDeleteView, {"authtoken_id": uuid.uuid4()}),
        ):
            with self.subTest(view=view_class.__name__):
                response, _ = self.call(view_class, **kwargs)
                self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_apis_report_errors(self):
        """
        Test how the clone, delete and rename APIs report an error.

        A validation error, or a name that the user already has, is a 400. Any other error is a failure of the platform,
        so it is a 500 without the error's text.
        """
        duplicate = IntegrityError(1062, "Duplicate entry 'x' for key 'unique_name'")
        for name, method, args in (
            (WebNames.clone, "clone_with_token", [self.token_id, "test_listview_api_errors_clone"]),
            (WebNames.delete, "delete", [self.token_id]),
            (WebNames.rename, "rename", [self.token_id, "test_listview_api_errors_rename"]),
        ):
            url = reverse(f"{WebNames.namespace}:{name}", args=args)
            send = partial(self.client.post, url)
            with self.subTest(api=name):
                assert_reports_errors(self, send, raising(SmarterAuthToken, method))
                assert_reports_errors(self, send, raising(SmarterAuthToken, method), client_error=duplicate)
        self.assertTrue(SmarterAuthToken.objects.filter(key_id=self.token_id, name=self.token.name).exists())

    def test_delete_url(self):
        """Test that a key can be deleted by the url that has its ``key_id``."""
        url = reverse(f"{WebNames.namespace}:{WebNames.delete}", args=[self.token_id])
        response = self.client.post(url)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
