"""Test the cached pages of the list APIs, :mod:`smarter.apps.core.account.api.web.listview`."""

import copy
from http import HTTPStatus
from unittest.mock import patch
from urllib.parse import urlencode

from django.db import connection, transaction
from django.db.models.signals import m2m_changed, post_save
from django.test import Client, RequestFactory
from django.test.utils import CaptureQueriesContext
from django.urls import resolve, reverse

from smarter.apps.backoffice.connection.models import ApiConnection
from smarter.apps.backoffice.guardrail.api.web.urls import GuardrailApiWebReverseNames
from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.guardrail.tests.base_classes import GUARDRAIL_DEFAULTS
from smarter.apps.backoffice.guardrail.views.listview.api import GuardrailListApiView
from smarter.apps.core.account.api.web.listview import (
    LISTVIEW_PAGE_SUFFIX,
    ListviewPageRequest,
    SmarterListApiView,
    listview_registry,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.drf.views.listview.api import AuthTokenListApiView
from smarter.common.conf import smarter_settings
from smarter.lib import json
from smarter.lib.django.listview_cache import (
    LISTVIEW_CACHE_ALL,
    connect_listview_cache,
    invalidate_listview_cache,
    listview_cache_generation,
)

from .mixins import TestAccountMixin

TEST_KIND = "TestListviewKind"
"""A list that no app connects, so that only these tests change its generation."""


class TestListviewPageRequest(TestAccountMixin):
    """
    Test the request with which a page of a list is serialized for the cache.

    The page is cached per user, for any host, so the request has the user and the platform's own host.
    """

    def test_has_the_user_and_the_platform_host(self):
        """The request has the user, and the platform's host and scheme, so that a file field's url is absolute."""
        request = ListviewPageRequest(self.user_profile.user)
        self.assertEqual(request.user, self.user_profile.user)
        self.assertEqual(
            request.build_absolute_uri("/media/provider/provider_logos/logo.png"),
            f"{smarter_settings.environment_url.rstrip('/')}/media/provider/provider_logos/logo.png",
        )


class TestListviewCacheGeneration(TestAccountMixin):
    """
    Test the generation number that makes a list's cached pages stale.

    A page is cached under the generations of its list and of its user. Changing a generation therefore makes every page
    of it stale without deleting any. The change waits for the transaction to commit, so that no other request caches
    the old rows under the new generation.
    """

    def test_stable_until_invalidated(self):
        """A generation stays the same until it is invalidated, and then changes."""
        generation = listview_cache_generation(TEST_KIND, None)
        self.assertEqual(listview_cache_generation(TEST_KIND, None), generation)
        listview_cache_generation.invalidate(TEST_KIND, None)
        self.assertNotEqual(listview_cache_generation(TEST_KIND, None), generation)

    def test_user_generation_is_separate(self):
        """Invalidating a user's generation of a list leaves the list's own generation alone."""
        generation = listview_cache_generation(TEST_KIND, None)
        user_generation = listview_cache_generation(TEST_KIND, self.user_profile.id)
        listview_cache_generation.invalidate(TEST_KIND, self.user_profile.id)
        self.assertEqual(listview_cache_generation(TEST_KIND, None), generation)
        self.assertNotEqual(listview_cache_generation(TEST_KIND, self.user_profile.id), user_generation)

    def test_invalidate_waits_for_the_commit(self):
        """``invalidate_listview_cache()`` changes the generation only when the transaction commits."""
        generation = listview_cache_generation(TEST_KIND, None)
        with transaction.atomic():
            invalidate_listview_cache(TEST_KIND)
            self.assertEqual(listview_cache_generation(TEST_KIND, None), generation)
        self.assertNotEqual(listview_cache_generation(TEST_KIND, None), generation)


class TestConnectListviewCache(TestAccountMixin):
    """
    Test connect_listview_cache(), which invalidates a list when a model that it shows changes.

    The class connects a list of a made-up kind to ConnectionBase, whose subclasses must be connected too, because each
    sends its own signals. The tests send the signals and compare the list's generation before and after.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        connect_listview_cache(TEST_KIND, "connection.ConnectionBase")

    def test_subclasses_are_connected(self):
        """A multi-table child, e.g. ApiConnection, is connected too, since it sends post_save as itself."""
        dispatch_uid = f"smarter.lib.django.listview_cache.{TEST_KIND}.connection.ApiConnection.post_save"
        lookup_keys = [lookup_key for lookup_key, *_ in post_save.receivers]
        self.assertTrue(any(key[0] == dispatch_uid for key in lookup_keys), dispatch_uid)

    def test_dependent_apps_are_connected(self):
        """Each app whose resources a core app's list shows connects its own models to that list."""
        connected_models = {
            "Secret": [
                "connection.ConnectionBase",
                "llmhost.LLMHost",
                "llmtool.PluginDataWebsearch",
                "mcpclient.MCPClient",
                "provider.Provider",
                "proxy.Proxy",
                "secret.Secret",
                "vectorsearch.Vectorsearch",
                "vectorstore.VectorstoreMeta",
            ],
            "SmarterAuthToken": ["drf.SmarterAuthToken", "drf.SmarterAuthTokenTag", "llmclient.LLMClientAPIKey"],
            "CustomDomain": ["customdomain.CustomDomain", "customdomain.CustomDomainDNS", "llmclient.LLMClient"],
        }
        dispatch_uids = {lookup_key[0] for lookup_key, *_ in post_save.receivers}
        for kind, labels in connected_models.items():
            for label in labels:
                with self.subTest(kind=kind, model=label):
                    self.assertIn(f"smarter.lib.django.listview_cache.{kind}.{label}.post_save", dispatch_uids)

    def test_m2m_changed_invalidates_after_the_change(self):
        """``m2m_changed`` invalidates the list on its ``post_`` actions, not its ``pre_`` ones, also for a subclass."""
        generation = listview_cache_generation(TEST_KIND, None)
        m2m_changed.send(sender=ApiConnection, instance=None, action="pre_add", reverse=False, model=None, pk_set=set())
        self.assertEqual(listview_cache_generation(TEST_KIND, None), generation)
        m2m_changed.send(
            sender=ApiConnection, instance=None, action="post_add", reverse=False, model=None, pk_set=set()
        )
        self.assertNotEqual(listview_cache_generation(TEST_KIND, None), generation)

    def test_profile_change_invalidates_every_list(self):
        """Saving a user profile invalidates every list, since it can change what any user sees."""
        generation = listview_cache_generation(LISTVIEW_CACHE_ALL, None)
        UserProfile.objects.get(pk=self.user_profile.pk).save()
        self.assertNotEqual(listview_cache_generation(LISTVIEW_CACHE_ALL, None), generation)


class TestSmarterListApiView(TestAccountMixin):
    """
    Test the caching, the filters and the number of queries of SmarterListApiView, with the Guardrail list.

    Every page, search, ordering and filter is cached separately, for each user. A page becomes stale when a resource
    that it shows is saved or deleted, or its annotations change, but not after a ``QuerySet.update()``, which sends no
    signal. :meth:`setUp` creates a Guardrail and signs in the admin user, and :meth:`listed` requests the list.
    ``build_page()`` is patched where a test checks whether a page came from the cache.
    """

    def setUp(self):
        super().setUp()
        self.guardrail = Guardrail.objects.create(
            name="test_listview_guardrail", user_profile=self.user_profile, **copy.deepcopy(GUARDRAIL_DEFAULTS)
        )
        self.addCleanup(Guardrail.objects.filter(pk=self.guardrail.pk).delete)
        self.client = Client()
        self.client.force_login(self.admin_user)
        self.addCleanup(self.client.logout)

    def listed(self, ownership_filter: str = "owned", **params) -> dict:
        """Return the Guardrail list api's response, for the admin user."""
        url = reverse(
            f"{GuardrailApiWebReverseNames.namespace}:{GuardrailApiWebReverseNames.listview}",
            kwargs={"ownership_filter": ownership_filter},
        )
        if params:
            # a list value repeats its parameter, e.g. tag=["a", "b"] is ?tag=a&tag=b.
            url += "?" + urlencode(params, doseq=True)
        response = self.client.post(url)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
        return json.loads(response.content)

    def names(self, data: dict) -> list[str]:
        """Return the names of a response's objects."""
        return [item["name"] for item in data["objects"]]

    def test_page_is_cached(self):
        """The second request for the same page is served from the cache, without building it."""
        with patch.object(GuardrailListApiView, "build_page", wraps=GuardrailListApiView.build_page) as build:
            first = self.listed()
            second = self.listed()
        self.assertEqual(build.call_count, 1)
        self.assertEqual(first, second)
        self.assertIn(self.guardrail.name, self.names(first))
        self.assertEqual(set(first), {"user", "admin", "objects", "pagination"})

    def test_every_page_is_cached_apart(self):
        """Each page, search and ordering is cached separately."""
        with patch.object(GuardrailListApiView, "build_page", wraps=GuardrailListApiView.build_page) as build:
            self.listed()
            self.listed(search="no_such_guardrail")
            self.listed(ordering="-name")
        self.assertEqual(build.call_count, 3)

    def test_save_makes_the_page_stale(self):
        """Saving a resource that the list shows makes its cached pages stale."""
        self.listed()
        self.guardrail.description = "A description changed by test_save_makes_the_page_stale."
        self.guardrail.save()
        item = next(item for item in self.listed()["objects"] if item["name"] == self.guardrail.name)
        self.assertEqual(item["description"], self.guardrail.description)

    def test_delete_makes_the_page_stale(self):
        """Deleting a resource that the list shows makes its cached pages stale."""
        self.assertIn(self.guardrail.name, self.names(self.listed()))
        Guardrail.objects.filter(pk=self.guardrail.pk).delete()
        self.assertNotIn(self.guardrail.name, self.names(self.listed()))

    def test_invalidate_cache_rebuilds_the_page(self):
        """?invalidate_cache=true, the list's Refresh button, builds the user's page again."""
        self.listed()
        with patch.object(GuardrailListApiView, "build_page", wraps=GuardrailListApiView.build_page) as build:
            self.listed(invalidate_cache="true")
        self.assertEqual(build.call_count, 1)

    def test_update_is_not_seen_until_invalidated(self):
        """A QuerySet.update() sends no signal: the page is stale until the list is invalidated."""
        self.listed()
        Guardrail.objects.filter(pk=self.guardrail.pk).update(description="Changed by update().")
        item = next(item for item in self.listed()["objects"] if item["name"] == self.guardrail.name)
        self.assertNotEqual(item["description"], "Changed by update().")
        invalidate_listview_cache("Guardrail")
        item = next(item for item in self.listed()["objects"] if item["name"] == self.guardrail.name)
        self.assertEqual(item["description"], "Changed by update().")

    def test_pages_are_per_user(self):
        """A user never gets another user's cached page."""
        self.assertIn(self.guardrail.name, self.names(self.listed("owned")))
        self.client.force_login(self.non_admin_user)
        self.assertNotIn(self.guardrail.name, self.names(self.listed("owned")))

    def test_invalid_ownership_filter(self):
        """An unknown ownership filter is a bad request."""
        request = RequestFactory().post("/")
        request.user = self.admin_user
        view = GuardrailListApiView()
        view.setup(request)
        response = view.post(request, ownership_filter="everything")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)

    def test_queryset_fetches_owner_and_tags(self):
        """The queryset joins the owner, and prefetches the tags of a model whose tags are a relation."""
        queryset = GuardrailListApiView.get_queryset(self.admin_user, "owned")
        select_related = queryset.query.select_related
        assert isinstance(select_related, dict)
        self.assertIn("user_profile", select_related)
        # _prefetch_related_lookups is private, and not in django-stubs.
        self.assertIn("tags", queryset._prefetch_related_lookups)  # type: ignore[attr-defined]  # pylint: disable=W0212

    def test_api_key_tags_are_prefetched(self):
        """An API key's tags, which are in a table of their own, are prefetched like those of any other resource."""
        queryset = AuthTokenListApiView.get_queryset(self.admin_user, "all")
        # _prefetch_related_lookups is private, and not in django-stubs.
        self.assertIn("tags", queryset._prefetch_related_lookups)  # type: ignore[attr-defined]  # pylint: disable=W0212

    def test_page_costs_few_queries(self):
        """A page of many resources costs a fixed number of queries, not a few per resource."""
        for i in range(5):
            guardrail = Guardrail.objects.create(
                name=f"test_listview_guardrail_{i}", user_profile=self.user_profile, **copy.deepcopy(GUARDRAIL_DEFAULTS)
            )
            self.addCleanup(Guardrail.objects.filter(pk=guardrail.pk).delete)
        with CaptureQueriesContext(connection) as few:
            self.listed(page_size="2", invalidate_cache="true")
        with CaptureQueriesContext(connection) as many:
            self.listed(page_size="6", invalidate_cache="true")
        # each owned guardrail still asks once whether an LLMClient uses it (see user_can_delete).
        self.assertLessEqual(len(many.captured_queries) - len(few.captured_queries), 4)

    def test_annotations_cost_one_query_per_page(self):
        """The page's annotations are read in one query, not one per resource."""
        key = f"listview-{self.hash_suffix}.example.com/n"
        names = []
        for i in range(5):
            guardrail = Guardrail.objects.create(
                name=f"test_listview_annotated_{i}",
                user_profile=self.user_profile,
                annotations={key: str(i)},
                **copy.deepcopy(GUARDRAIL_DEFAULTS),
            )
            self.addCleanup(Guardrail.objects.filter(pk=guardrail.pk).delete)
            names.append(guardrail.name)
        with CaptureQueriesContext(connection) as few:
            self.listed(page_size="2", invalidate_cache="true", annotation=key)
        with CaptureQueriesContext(connection) as many:
            data = self.listed(page_size="5", invalidate_cache="true", annotation=key)
        # the ?annotation= filter is a subquery of the page's own queries; only reads come from the table.
        annotation_queries = [
            q["sql"] for q in many.captured_queries if "FROM `annotation_annotation` WHERE" in q["sql"]
        ]
        self.assertEqual(len(annotation_queries), 1, annotation_queries)
        # each owned guardrail still asks once whether an LLMClient uses it (see user_can_delete).
        self.assertLessEqual(len(many.captured_queries) - len(few.captured_queries), 3)
        self.assertEqual(
            {item["name"]: item["annotations"] for item in data["objects"]},
            {name: {key: str(i)} for i, name in enumerate(names)},
        )

    def test_tags_and_annotations_narrow_the_page(self):
        """``?tag=`` and ``?annotation=``, each repeatable, filter the page, which reports the applied filters."""
        tag = f"listview_tag_{self.hash_suffix}"
        key = f"listview-{self.hash_suffix}.example.com/team"
        self.guardrail.tags.add(tag)
        self.guardrail.set_annotation(key, "a")

        data = self.listed(tag=[tag, tag], annotation=f"{key}=a")
        self.assertEqual(self.names(data), [self.guardrail.name])
        self.assertEqual(data["pagination"]["tags"], [tag])
        self.assertEqual(data["pagination"]["annotations"], [f"{key}=a"])
        self.assertEqual(data["pagination"]["annotationError"], "")
        self.assertEqual(self.names(self.listed(tag=[tag, "no_such_tag"])), [])
        self.assertEqual(self.names(self.listed(annotation=f"{key}!=a")), [])

    def test_invalid_annotation_is_reported_not_applied(self):
        """An invalid annotation selector leaves the page unfiltered, and the page reports the reason."""
        data = self.listed(annotation="Bad Key=x")
        self.assertIn(self.guardrail.name, self.names(data))
        self.assertEqual(data["pagination"]["annotations"], [])
        self.assertIn("Bad Key", data["pagination"]["annotationError"])

    def test_tags_and_annotations_are_cached_apart(self):
        """Each tag and annotation selector is cached separately."""
        with patch.object(GuardrailListApiView, "build_page", wraps=GuardrailListApiView.build_page) as build:
            self.listed()
            self.listed(tag="a")
            self.listed(annotation="example.com/a")
            self.listed(tag="a")
        self.assertEqual(build.call_count, 3)

    def test_annotation_change_makes_the_page_stale(self):
        """Changing an annotation without saving the resource still makes every list's pages stale."""
        key = f"listview-{self.hash_suffix}.example.com/stale"
        self.assertEqual(self.names(self.listed(annotation=key)), [])
        self.guardrail.set_annotation(key, "x")
        self.assertEqual(self.names(self.listed(annotation=key)), [self.guardrail.name])


class TestListviewRegistry(TestAccountMixin):
    """
    Test listview_registry(), which maps every list of the web console to its page.

    A list API that is missing from the registry fails here. The tests read the real urls and views.
    """

    def test_every_list_api_has_its_page(self):
        """Every list api in the code is in the registry, with the url of its own console page."""

        def subclasses(cls):
            for subclass in cls.__subclasses__():
                yield subclass
                yield from subclasses(subclass)

        registry = {entry.view_class: entry for entry in listview_registry()}
        for view_class in subclasses(SmarterListApiView):
            if view_class.__module__.endswith("tests") or ".tests." in view_class.__module__:
                continue
            with self.subTest(view=view_class.__name__):
                self.assertIn(view_class, registry)
                page = resolve(registry[view_class].page_url).func.view_class  # type: ignore[attr-defined]
                self.assertTrue(page.__name__.endswith(LISTVIEW_PAGE_SUFFIX), page)
                self.assertEqual(page.__name__, view_class.__name__.replace("ListApiView", LISTVIEW_PAGE_SUFFIX))

    def test_labels(self):
        """A list is labeled by its listview_label, or else its model's plural verbose name."""
        labels = {entry.view_class.__name__: entry.label for entry in listview_registry()}
        self.assertEqual(labels["GuardrailListApiView"], "Guardrails")
        self.assertEqual(labels["ConnectionListApiView"], "Connections")

    def test_plugins_page_is_the_sidebars(self):
        """A urlconf included twice gives the page of its shallowest inclusion, which the sidebar links to."""
        pages = {entry.view_class.__name__: entry.page_url for entry in listview_registry()}
        self.assertEqual(pages["PluginListApiView"], "/llm-tools/")
