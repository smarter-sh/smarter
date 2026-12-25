"""
URL configuration for the web console's api, mounted at ``/api/web/``.

Each Django app that has a console page with a React app mounts its endpoints here, under its
app label, from its own ``api/web/urls.py``, e.g. ``/api/web/guardrail/listview/``. The
endpoints are internal to the web console: see :mod:`smarter.apps.backoffice.api.web`.

These endpoints are part of Smarter's Django-React integration. The Django view that renders a
console page reverses their urls and passes them to the page's React app, in the attributes of
its root element, and the app calls them with the browser's Django session and CSRF token. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import include, path

from smarter.apps.backoffice.api.v1.cli.const import namespace as cli_namespace
from smarter.apps.backoffice.connection.api.web import urls as connection_web_urls
from smarter.apps.backoffice.connection.const import namespace as connection_namespace
from smarter.apps.backoffice.console.api.web import urls as console_web_urls
from smarter.apps.backoffice.console.api.web.reports import (
    urls as account_reports_web_urls,
)
from smarter.apps.backoffice.console.api.web.reports.urls import (
    namespace as account_reports_namespace,
)
from smarter.apps.backoffice.console.const import namespace as console_namespace
from smarter.apps.backoffice.console.session.views import ConsoleSessionView
from smarter.apps.backoffice.guardrail.api.web import urls as guardrail_web_urls
from smarter.apps.backoffice.guardrail.const import namespace as guardrail_namespace
from smarter.apps.backoffice.llmhost.api.web import urls as llmhost_web_urls
from smarter.apps.backoffice.llmhost.const import namespace as llmhost_namespace
from smarter.apps.backoffice.llmtool.api.web import urls as llmtool_web_urls
from smarter.apps.backoffice.llmtool.const import namespace as llmtool_namespace
from smarter.apps.backoffice.mcpclient.api.web import urls as mcpclient_web_urls
from smarter.apps.backoffice.mcpclient.const import namespace as mcpclient_namespace
from smarter.apps.backoffice.orchestrator.api.web import urls as orchestrator_web_urls
from smarter.apps.backoffice.orchestrator.const import (
    namespace as orchestrator_namespace,
)
from smarter.apps.backoffice.prompt.api.web import urls as prompt_web_urls
from smarter.apps.backoffice.prompt.const import namespace as prompt_namespace
from smarter.apps.backoffice.provider.api.web import urls as provider_web_urls
from smarter.apps.backoffice.provider.const import namespace as provider_namespace
from smarter.apps.backoffice.proxy.api.web import urls as proxy_web_urls
from smarter.apps.backoffice.proxy.const import namespace as proxy_namespace
from smarter.apps.backoffice.storage.api.web import urls as storage_web_urls
from smarter.apps.backoffice.storage.const import namespace as storage_namespace
from smarter.apps.backoffice.vectorsearch.api.web import urls as vectorsearch_web_urls
from smarter.apps.backoffice.vectorsearch.const import (
    namespace as vectorsearch_namespace,
)
from smarter.apps.backoffice.vectorstore.api.web import urls as vectorstore_web_urls
from smarter.apps.backoffice.vectorstore.const import namespace as vectorstore_namespace
from smarter.apps.core.account.api.web import urls as account_web_urls
from smarter.apps.core.account.const import namespace as account_namespace
from smarter.apps.core.customdomain.api.web import urls as customdomain_web_urls
from smarter.apps.core.customdomain.const import namespace as customdomain_namespace
from smarter.apps.core.drf.api.web import urls as drf_web_urls
from smarter.apps.core.drf.const import namespace as drf_namespace
from smarter.apps.core.infrastructure.api.web import urls as infrastructure_web_urls
from smarter.apps.core.infrastructure.const import namespace as infrastructure_namespace
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.apps.core.platform.sam.apps import SamAppUrls, sam_app_urlpatterns
from smarter.apps.core.secret.api.web import urls as secret_web_urls
from smarter.apps.core.secret.const import namespace as secret_namespace
from smarter.apps.frontoffice.appbuilder.api.web import urls as appbuilder_web_urls
from smarter.apps.frontoffice.appbuilder.const import namespace as appbuilder_namespace
from smarter.apps.frontoffice.catalog.api.web import urls as catalog_web_urls
from smarter.apps.frontoffice.catalog.const import namespace as catalog_namespace
from smarter.apps.frontoffice.interview.api.web import urls as interview_web_urls
from smarter.apps.frontoffice.interview.const import namespace as interview_namespace
from smarter.apps.frontoffice.llmclient.api.web import urls as llmclient_web_urls
from smarter.apps.frontoffice.llmclient.const import namespace as llmclient_namespace
from smarter.common.conf import smarter_settings
from smarter.common.utils import to_snake_case

from .cli import urls as cli_web_urls
from .const import namespace
from .repository_apply import urls as repository_apply_web_urls

app_name = namespace


class ApiWebReverseNames:
    """The names of the web console api's own urls, the ones that belong to no Django app."""

    namespace = path_namespace

    console_session_view = to_snake_case(ConsoleSessionView.__name__)


urlpatterns = [
    path("session/", ConsoleSessionView.as_view(), name=ApiWebReverseNames.console_session_view),
    path(f"{account_namespace}/", include(account_web_urls, namespace=account_namespace)),
    # the Reports page's Users reports, at /api/web/account/reports/, which the dashboard serves.
    path(
        f"{account_namespace}/reports/",
        include(account_reports_web_urls, namespace=account_reports_namespace),
    ),
    # the one path that isn't its namespace: it matches the console page, /authtoken/.
    path("authtoken/", include(drf_web_urls, namespace=drf_namespace)),
    path(f"{cli_namespace}/", include(cli_web_urls, namespace=cli_namespace)),
    # the Apply page's batch apply of a GitHub repository.
    path("repository-apply/", include(repository_apply_web_urls, namespace=repository_apply_web_urls.app_name)),
    path(f"{console_namespace}/", include(console_web_urls, namespace=console_namespace)),
    path(f"{infrastructure_namespace}/", include(infrastructure_web_urls, namespace=infrastructure_namespace)),
    path(f"{llmclient_namespace}/", include(llmclient_web_urls, namespace=llmclient_namespace)),
    path(f"{prompt_namespace}/", include(prompt_web_urls, namespace=prompt_namespace)),
]

SAM_APP_WEB_API_URLS: list[SamAppUrls] = [
    SamAppUrls(
        "app_connection_enable", "Connection", f"{connection_namespace}/", connection_web_urls, connection_namespace
    ),
    SamAppUrls(
        "app_customdomain_enable",
        "CustomDomain",
        f"{customdomain_namespace}/",
        customdomain_web_urls,
        customdomain_namespace,
    ),
    SamAppUrls("app_guardrail_enable", "Guardrail", f"{guardrail_namespace}/", guardrail_web_urls, guardrail_namespace),
    SamAppUrls("app_interview_enable", "Interview", f"{interview_namespace}/", interview_web_urls, interview_namespace),
    SamAppUrls("app_catalog_enable", "Catalog", f"{catalog_namespace}/", catalog_web_urls, catalog_namespace),
    SamAppUrls("app_llmhost_enable", "LLMHost", f"{llmhost_namespace}/", llmhost_web_urls, llmhost_namespace),
    SamAppUrls("app_llmtool_enable", "LLMTool", f"{llmtool_namespace}/", llmtool_web_urls, llmtool_namespace),
    SamAppUrls("app_mcpclient_enable", "MCPClient", f"{mcpclient_namespace}/", mcpclient_web_urls, mcpclient_namespace),
    SamAppUrls(
        "app_orchestrator_enable",
        "Orchestrator",
        f"{orchestrator_namespace}/",
        orchestrator_web_urls,
        orchestrator_namespace,
    ),
    SamAppUrls("app_provider_enable", "Provider", f"{provider_namespace}/", provider_web_urls, provider_namespace),
    SamAppUrls("app_proxy_enable", "Proxy", f"{proxy_namespace}/", proxy_web_urls, proxy_namespace),
    SamAppUrls("app_secret_enable", "Secret", f"{secret_namespace}/", secret_web_urls, secret_namespace),
    SamAppUrls("app_storage_enable", "Storage", f"{storage_namespace}/", storage_web_urls, storage_namespace),
    SamAppUrls(
        "app_vectorsearch_enable",
        "VectorSearch",
        f"{vectorsearch_namespace}/",
        vectorsearch_web_urls,
        vectorsearch_namespace,
    ),
    SamAppUrls(
        "app_vectorstore_enable",
        "Vectorstore",
        f"{vectorstore_namespace}/",
        vectorstore_web_urls,
        vectorstore_namespace,
    ),
]
"""
The web console api endpoints of the SAM resource apps.

Each app's endpoints are mounted only if its ``smarter_settings.enable_<app>`` flag is true. See
:mod:`smarter.apps.core.platform.sam.apps`.
"""

urlpatterns += sam_app_urlpatterns(smarter_settings, SAM_APP_WEB_API_URLS, "web console API")

# App Builder has no SAM kind, so its flag isn't one of the SAM apps'.
if smarter_settings.app_appbuilder_enable:
    urlpatterns += [path(f"{appbuilder_namespace}/", include(appbuilder_web_urls, namespace=appbuilder_namespace))]
