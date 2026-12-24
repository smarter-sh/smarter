"""Test the auth token list view's web console api, :mod:`smarter.apps.core.drf.views.listview.api`."""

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
from smarter.lib import json
from smarter.lib.unittest.error_responses import assert_reports_errors, raising


class TestAuthTokenListApi(TestAccountMixin):
    """Test listing, cloning, renaming and deleting auth tokens with the web console api."""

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
        """Call a view directly, as the admin user, with the kwargs that the view reads."""
        request = self.factory.post("/", HTTP_HOST="localhost:9357")
        SessionMiddleware(lambda r: None).process_request(request)  # type: ignore[arg-type]
        request.user = self.admin_user
        response = view_class.as_view()(request, **kwargs)
        return response, json.loads(response.content)

    def test_web_api_paths(self):
        """Test that the list page's endpoints are in the web console's api."""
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
        """Test that the list includes the user's token, for each ownership filter."""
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
        """Test that the list searches all of the user's tokens, a page at a time, and describes the page."""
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
        """Test that the list sorts by each of its columns, both ways, and returns each key's expiry and scope."""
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
        """Test that a missing id or name is a 400."""
        for view_class, kwargs, status in (
            (AuthTokenListApiCloneView, {}, HTTPStatus.BAD_REQUEST),
            (AuthTokenListApiRenameView, {"authtoken_id": self.token_id}, HTTPStatus.BAD_REQUEST),
            (AuthTokenListApiDeleteView, {}, HTTPStatus.BAD_REQUEST),
        ):
            with self.subTest(view=view_class.__name__, kwargs=kwargs):
                response, _ = self.call(view_class, **kwargs)
                self.assertEqual(response.status_code, status)

    def test_urls(self):
        """Test cloning and renaming a token by its urls, which identify it by its key_id."""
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
        Test how the clone, delete and rename apis report an error.

        A validation error, or a name that the user already has, is a bad request. Any other error
        is the server's fault: the catch-all answers 500, without the error's text.
        """
        duplicate = IntegrityError(1062, "Duplicate entry 'x' for key 'unique_name'")
        for name, method, args in (
            (WebNames.clone, "clone", [self.token_id, "test_listview_api_errors_clone"]),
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
        """Test deleting a token by its url."""
        url = reverse(f"{WebNames.namespace}:{WebNames.delete}", args=[self.token_id])
        response = self.client.post(url)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
