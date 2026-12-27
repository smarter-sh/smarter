"""
Test the views of the usage reports, :mod:`smarter.apps.core.account.reports.engine.views`, at the url of every kind.

Each app mounts the engine's views for its own kind of resource in the web console's API. A user who may read a resource
gets its usage report and its history, and a summary lists every resource of the kind. An invalid query is a 400, and a
resource that the user may not read, or that doesn't exist, is a 404.
"""

import uuid
from dataclasses import dataclass
from http import HTTPStatus

from django.db.models import Model
from django.test import Client, RequestFactory

from smarter.apps.backoffice.llmtool.api.web.reports.urls import (
    LLMToolReportsApiWebReverseNames,
)
from smarter.apps.backoffice.mcpclient.api.web.reports.urls import (
    MCPClientReportsApiWebReverseNames,
)
from smarter.apps.backoffice.vectorsearch.api.web.reports.urls import (
    VectorsearchReportsApiWebReverseNames,
)
from smarter.apps.backoffice.vectorstore.api.web.reports.urls import (
    VectorstoreReportsApiWebReverseNames,
)
from smarter.apps.core.account.reports.engine.views import (
    USAGE_QUERY_FIELDS,
    query_fields,
)
from smarter.apps.core.customdomain.api.web.reports.urls import (
    CustomDomainReportsApiWebReverseNames,
)
from smarter.apps.core.drf.api.web.reports.urls import ApiKeyReportsApiWebReverseNames
from smarter.apps.frontoffice.llmclient.api.web.reports.urls import (
    LLMClientReportsApiWebReverseNames,
)
from smarter.lib.django.shortcuts import reverse
from smarter.lib.reports.engine.contract import (
    ResourceHistoryPage,
    ResourceUsageReport,
    ResourceUsageSummary,
)

from .base_classes import ResourceReportsTestBase, at


@dataclass
class Route:
    """
    The report urls of one kind of resource, for the tests that run once per kind.

    :class:`TestResourceReportViews` creates one per kind in ``setUpClass()``.

    - ``kind``: the kind's name, as in a record locator.
    - ``namespace``: the url namespace of the kind's reports.
    - ``summary``, ``usage`` and ``history``: the reverse names of the three views.
    - ``url_kwarg``: the path parameter that identifies the resource.
    - ``missing_id``: an id that no resource of the kind has, for the tests of a 404.
    """

    kind: str
    namespace: str
    summary: str
    usage: str
    history: str
    url_kwarg: str
    missing_id: object


class TestResourceReportViews(ResourceReportsTestBase):
    """
    Test every kind's summary, usage report and history through the web console's urls.

    The class records one prompt of the staff user, with an API key and a tool, and builds a :class:`Route` for each
    kind. An account administrator gets all three reports of each kind; a user of another account and an anonymous
    visitor get none.
    """

    routes: list[Route]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.record_prompt(cls.staff_user_profile, at(2), api_key=cls.api_key, tools=(cls.mcpclient.record_locator,))
        llmclient = LLMClientReportsApiWebReverseNames
        api_key = ApiKeyReportsApiWebReverseNames
        domain = CustomDomainReportsApiWebReverseNames
        llmtool = LLMToolReportsApiWebReverseNames
        mcpclient = MCPClientReportsApiWebReverseNames
        search = VectorsearchReportsApiWebReverseNames
        store = VectorstoreReportsApiWebReverseNames
        cls.routes = [
            Route(
                "llmclient",
                llmclient.namespace,
                llmclient.summary,
                llmclient.usage,
                llmclient.history,
                "llmclient_id",
                0,
            ),
            Route("apikey", api_key.namespace, api_key.summary, api_key.usage, api_key.history, "key_id", uuid.uuid4()),
            Route(
                "customdomain", domain.namespace, domain.summary, domain.usage, domain.history, "custom_domain_id", 0
            ),
            Route("llmtool", llmtool.namespace, llmtool.summary, llmtool.usage, llmtool.history, "plugin_id", 0),
            Route(
                "extension",
                llmtool.namespace,
                llmtool.extension_summary,
                llmtool.extension_usage,
                llmtool.extension_history,
                "slug",
                "no-such-extension",
            ),
            Route(
                "mcpclient",
                mcpclient.namespace,
                mcpclient.summary,
                mcpclient.usage,
                mcpclient.history,
                "mcpclient_id",
                0,
            ),
            Route("vectorsearch", search.namespace, search.summary, search.usage, search.history, "vectorsearch_id", 0),
            Route("vectorstore", store.namespace, store.summary, store.usage, store.history, "vectorstore_id", 0),
        ]

    def resource_of(self, route: Route) -> tuple[Model, object]:
        """Return the test's resource of a route's kind, and the id by which its urls identify it."""
        resources: dict[str, tuple[Model, object]] = {
            "llmclient": (self.llmclient, self.llmclient.pk),
            "apikey": (self.api_key, self.api_key.key_id),
            "customdomain": (self.custom_domain, self.custom_domain.pk),
            "llmtool": (self.plugin, self.plugin.pk),
            "extension": (self.extension, self.extension.slug),
            "mcpclient": (self.mcpclient, self.mcpclient.pk),
            "vectorsearch": (self.vectorsearch, self.vectorsearch.pk),
            "vectorstore": (self.vectorstore, self.vectorstore.pk),
        }
        return resources[route.kind]

    def url(self, route: Route, name: str, resource_id: object = None) -> str:
        """Return one of a route's urls."""
        if resource_id is None:
            return reverse(f"{route.namespace}:{name}")
        return reverse(f"{route.namespace}:{name}", kwargs={route.url_kwarg: resource_id})

    def client_for(self, user) -> Client:
        """Return a client that is signed in as the user."""
        client = Client()
        client.force_login(user)
        self.addCleanup(client.logout)
        return client

    def test_urls(self):
        """Each kind's reports are under its app's path."""
        expected = {
            "llmclient": "/api/web/llmclient/reports/",
            "apikey": "/api/web/authtoken/reports/",
            "customdomain": "/api/web/customdomain/reports/",
            "llmtool": "/api/web/llmtool/reports/",
            "extension": "/api/web/llmtool/reports/extensions/",
            "mcpclient": "/api/web/mcpclient/reports/",
            "vectorsearch": "/api/web/vectorsearch/reports/",
            "vectorstore": "/api/web/vectorstore/reports/",
        }
        for route in self.routes:
            with self.subTest(kind=route.kind):
                _, resource_id = self.resource_of(route)
                self.assertEqual(self.url(route, route.summary), f"{expected[route.kind]}summary/")
                usage_url = self.url(route, route.usage, resource_id)
                self.assertEqual(usage_url, f"{expected[route.kind]}usage/{resource_id}/")

    def test_reports(self):
        """An account administrator gets every kind's summary, usage report and history."""
        client = self.client_for(self.staff_user)
        for route in self.routes:
            with self.subTest(kind=route.kind):
                _, resource_id = self.resource_of(route)
                response = client.get(self.url(route, route.summary))
                self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
                summary = ResourceUsageSummary.model_validate(response.json())
                self.assertEqual(summary.kind, route.kind)
                response = client.get(self.url(route, route.usage, resource_id), {"granularity": "day"})
                self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
                report = ResourceUsageReport.model_validate(response.json())
                self.assertEqual(report.resource_id, str(resource_id))
                self.assertEqual(report.granularity, "day")
                response = client.get(self.url(route, route.history, resource_id), {"limit": "5"})
                self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
                page = ResourceHistoryPage.model_validate(response.json())
                self.assertEqual(page.kind, route.kind)

    def test_the_prompt_is_in_the_reports(self):
        """The LLMClient's, the API key's and the MCPClient's reports count the prompt."""
        client = self.client_for(self.staff_user)
        for route in self.routes:
            if route.kind not in ("llmclient", "apikey", "mcpclient"):
                continue
            with self.subTest(kind=route.kind):
                _, resource_id = self.resource_of(route)
                url = self.url(route, route.usage, resource_id)
                response = client.get(url, {"start": "2033-05-01", "end": "2033-05-31"})
                self.assertEqual(response.json()["totals"]["requests"], 1)

    def test_invalid_queries(self):
        """An invalid query is a 400, with the reason."""
        client = self.client_for(self.staff_user)
        for route in self.routes:
            with self.subTest(kind=route.kind):
                _, resource_id = self.resource_of(route)
                response = client.get(self.url(route, route.usage, resource_id), {"granularity": "decade"})
                self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
                self.assertIn("error", response.json())
                response = client.get(self.url(route, route.history, resource_id), {"before": "not-a-cursor"})
                self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
                response = client.get(self.url(route, route.summary), {"start": "2033-05-31", "end": "2033-05-01"})
                self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)

    def test_a_resource_that_does_not_exist(self):
        client = self.client_for(self.staff_user)
        for route in self.routes:
            with self.subTest(kind=route.kind):
                response = client.get(self.url(route, route.usage, route.missing_id))
                self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
                response = client.get(self.url(route, route.history, route.missing_id))
                self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_another_accounts_resource(self):
        """A user of another account may not read the account's resources: they are not found."""
        client = self.client_for(self.other_user)
        for route in self.routes:
            if route.kind == "extension":
                continue  # every account may use it
            with self.subTest(kind=route.kind):
                _, resource_id = self.resource_of(route)
                response = client.get(self.url(route, route.usage, resource_id))
                self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_anonymous(self):
        client = Client()
        route = self.routes[0]
        response = client.get(self.url(route, route.summary))
        self.assertIn(response.status_code, (HTTPStatus.FOUND, HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN))

    def test_query_fields(self):
        """Only the report's fields, with a value, are read."""
        request = RequestFactory().get("/", {"granularity": "week", "user": "", "x": "1"})
        self.assertEqual(query_fields(request, USAGE_QUERY_FIELDS), {"granularity": "week"})
