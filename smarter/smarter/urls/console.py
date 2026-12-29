"""
The url configuration of the web console, and of every host that no other configuration serves.

It mounts:

- the pages of the console. Most are served by one view,
  :class:`~smarter.apps.core.platform.console.app.ConsoleAppView`, which returns the single-page React app.
- the pages of each SAM resource app that is enabled (:data:`SAM_APP_CONSOLE_URLS`).
- the REST API, under ``/api/``.
- the Django admin, under ``/admin/``.
- the health checks, ``/healthz/`` and ``/readiness/``, and files such as ``robots.txt`` and ``sitemap.xml``.
- the endpoints of the LLMClients on verified custom domains, e.g. ``/prompt/``. No pattern of :mod:`smarter.hosts`
  matches a custom domain, so ``settings.DEFAULT_HOST`` brings its requests here.

**Importing the module configures the Django admin.** It replaces ``admin.site`` with
:data:`~smarter.apps.core.account.admin.site.smarter_restricted_admin_site`, imports the ``admin`` module of every app,
and registers the remaining models for superusers only.
"""

import sys

from django.apps import apps
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.admin.exceptions import AlreadyRegistered
from django.contrib.admindocs import urls as admindocs_urls
from django.urls import include, path, re_path
from django.views.generic.base import RedirectView
from django.views.i18n import JavaScriptCatalog
from django.views.static import serve
from social_django import urls as social_django_urls
from waffle import get_waffle_switch_model

from smarter.apps.backoffice.api import urls
from smarter.apps.backoffice.api.const import namespace as api_namespace
from smarter.apps.backoffice.connection import urls as connection_urls
from smarter.apps.backoffice.connection.const import namespace as connection_namespace
from smarter.apps.backoffice.console import urls as dashboard_urls
from smarter.apps.backoffice.console.dashboard.const import (
    namespace as dashboard_namespace,
)
from smarter.apps.backoffice.guardrail import urls as guardrail_urls
from smarter.apps.backoffice.guardrail.const import namespace as guardrail_namespace
from smarter.apps.backoffice.llmhost import urls as llmhost_urls
from smarter.apps.backoffice.llmhost.const import namespace as llmhost_namespace
from smarter.apps.backoffice.llmtool import urls as llmtool_urls
from smarter.apps.backoffice.llmtool.const import namespace as llmtool_namespace
from smarter.apps.backoffice.llmtool.extension import urls as extension_urls
from smarter.apps.backoffice.llmtool.views.file_library import FileLibraryFileView
from smarter.apps.backoffice.llmtool.views.media import PromptMediaView
from smarter.apps.backoffice.mcpclient import urls as mcp_urls
from smarter.apps.backoffice.mcpclient.const import namespace as mcp_namespace
from smarter.apps.backoffice.orchestrator import urls as orchestrator_urls
from smarter.apps.backoffice.orchestrator.const import (
    namespace as orchestrator_namespace,
)
from smarter.apps.backoffice.prompt import urls as prompt_urls
from smarter.apps.backoffice.prompt.const import namespace as prompt_workbench_namespace
from smarter.apps.backoffice.prompt.views.detailviews import (
    PromptAttachmentView,
    PromptConfigView,
    PromptFeedbackView,
    PromptTranscriptionView,
)
from smarter.apps.backoffice.provider import urls as provider_urls
from smarter.apps.backoffice.provider.const import namespace as provider_namespace
from smarter.apps.backoffice.proxy import urls as proxy_urls
from smarter.apps.backoffice.proxy.const import namespace as proxy_namespace
from smarter.apps.backoffice.storage import urls as storage_urls
from smarter.apps.backoffice.storage.const import namespace as storage_namespace
from smarter.apps.backoffice.vectorsearch import urls as vectorsearch_urls
from smarter.apps.backoffice.vectorsearch.const import (
    namespace as vectorsearch_namespace,
)
from smarter.apps.backoffice.vectorstore import urls as vectorstore_urls
from smarter.apps.backoffice.vectorstore.const import namespace as vectorstore_namespace
from smarter.apps.core.account import urls as account_urls
from smarter.apps.core.account.admin.site import (
    smarter_auto_model_admin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.const import namespace as account_namespace
from smarter.apps.core.account.session.language import set_language
from smarter.apps.core.account.urls import AccountReverseNames
from smarter.apps.core.account.views.budget import urls as budget_urls
from smarter.apps.core.account.views.budget.const import namespace as budget_namespace
from smarter.apps.core.customdomain import urls as customdomain_urls
from smarter.apps.core.customdomain.const import namespace as customdomain_namespace
from smarter.apps.core.docs import urls as docs_urls
from smarter.apps.core.docs.const import namespace as docs_namespace
from smarter.apps.core.docs.views.webserver import (
    FaviconView,
    HealthzView,
    ReadinessView,
    RobotsTxtView,
    SitemapXmlView,
)
from smarter.apps.core.drf import urls as drf_urls
from smarter.apps.core.drf.const import namespace as drf_namespace
from smarter.apps.core.infrastructure import urls as infrastructure_urls
from smarter.apps.core.infrastructure.const import namespace as infrastructure_namespace
from smarter.apps.core.platform.console.app import ConsoleAppView
from smarter.apps.core.platform.sam.apps import (
    SamAppUrls,
    app_is_enabled,
    get_sam_app,
    sam_app_urlpatterns,
)
from smarter.apps.core.secret import urls as secret_urls
from smarter.apps.core.secret.const import namespace as secret_namespace
from smarter.apps.frontoffice.appbuilder import urls as appbuilder_urls
from smarter.apps.frontoffice.appbuilder.const import namespace as appbuilder_namespace
from smarter.apps.frontoffice.catalog import urls as catalog_urls
from smarter.apps.frontoffice.catalog.const import namespace as catalog_namespace
from smarter.apps.frontoffice.interview import urls as interview_urls
from smarter.apps.frontoffice.interview.const import namespace as interview_namespace
from smarter.apps.frontoffice.llmclient.api.v1.views.default import (
    DefaultLLMClientApiView,
)
from smarter.apps.frontoffice.llmclient.views.endpoints import browser_friendly
from smarter.common.conf import smarter_settings
from smarter.common.const import SmarterEnvironments
from smarter.common.utils import to_snake_case
from smarter.lib import logging
from smarter.lib.django.csp import CSP_REPORT_PATH, CspReportView
from smarter.lib.django.http import error_handlers
from smarter.lib.django.waffle import SmarterSwitchAdmin

logger = logging.getSmarterLogger(__name__)


# -----------------------------------------------------------------------------
# Initialize custom admin site for Smarter
# -----------------------------------------------------------------------------
admin.site = smarter_restricted_admin_site
admin.autodiscover()

Switch = get_waffle_switch_model()
"""The model of waffle's switches, whose admin is :class:`~smarter.lib.django.waffle.SmarterSwitchAdmin`."""

smarter_restricted_admin_site.register(Switch, SmarterSwitchAdmin)

EXCLUDED_MODELS = [
    "knox.AuthToken",
    "waffle.Switch",
    "waffle.Sample",
    "waffle.Flag",
]
"""
The models of third-party apps that the loop below doesn't register.

API keys and switches have an admin of Smarter's own. Waffle's samples and flags have none.
"""

SMARTER_APP_LABELS = [
    "account",
    "api",
    "llmclient",
    "llmtool",
    "prompt",
    "provider",
    "vectorstore",
]
"""
The labels of the apps whose models the loop below doesn't register.

Each of these apps registers its models in its own ``admin`` module, with the permissions that suit them. A model that
the module leaves out therefore has no admin. The loop registers such a model of any other app for superusers.
"""

# -----------------------------------------------------------------------------
# Register every model that has no admin yet, for superusers only.
# -----------------------------------------------------------------------------
models = apps.get_models()
"""The models of all installed apps."""

for model in models:
    # pylint: disable=protected-access
    app_label = model._meta.app_label
    model_label = f"{app_label}.{model._meta.object_name}"

    # Smarter apps that are registered in their respective
    # admin modules.
    if app_label in SMARTER_APP_LABELS:
        continue

    # any other apps that require special handling (see above).
    if model_label in EXCLUDED_MODELS:
        continue

    try:
        # for anything that didn't pass muster, we register with
        # our own "superuser only" model configuration that will
        # limit visibility of the model to superusers only, and
        # build its list, filters and search from the model's fields.
        smarter_restricted_admin_site.register(model, smarter_auto_model_admin(model))
    except AlreadyRegistered:
        pass


name_prefix = "console"
"""The prefix of the url names that aren't in :class:`ConsoleReverseNames`, e.g. ``console_home``."""


class ConsoleReverseNames:
    """
    Reverse view names for the web console's root paths.

    The paths that have moved into the single-page console share one view,
    :class:`~smarter.apps.core.platform.console.app.ConsoleAppView`, so their names can't be derived from
    their views. They keep the names of the views that served them before, because emails, settings and
    templates reverse them, e.g. the password reset email's link and ``settings.LOGIN_URL``'s page.
    """

    login_view = "login_view"
    """The sign-in page."""

    doodle_view = "doodle_view"
    """The page of one doodle, by its day and region."""

    register_view = "account_register_view"
    """The page on which a visitor creates an account."""

    robots_txt = to_snake_case(RobotsTxtView.__name__)
    """``robots.txt``."""

    sitemap_xml = to_snake_case(SitemapXmlView.__name__)
    """``sitemap.xml``."""

    csp_report = to_snake_case(CspReportView.__name__)
    """The endpoint to which browsers report violations of the Content Security Policy."""

    file_library_file = to_snake_case(FileLibraryFileView.__name__)
    """The link of a FileLibraryPlugin to a file."""

    prompt_media = to_snake_case(PromptMediaView.__name__)
    """An image or a recording that the LLM made."""

    site_webmanifest = "site_webmanifest"
    """The web app manifest."""


urlpatterns = [
    # -----------------------------------
    # root paths
    # -----------------------------------
    path("", RedirectView.as_view(pattern_name="dashboard:dashboard"), name=f"{name_prefix}_home"),
    path("account/", include(account_urls, namespace=account_namespace)),
    path("admin/docs/", include(admindocs_urls)),
    path("admin/", admin.site.urls, name="django_admin"),
    path("api/", include(urls, namespace=api_namespace)),
    path("authtoken/", include(drf_urls, namespace=drf_namespace)),
    path("budget/", include(budget_urls, namespace=budget_namespace)),
    path("infrastructure/", include(infrastructure_urls, namespace=infrastructure_namespace)),
    path("dashboard/", include(dashboard_urls, namespace=dashboard_namespace)),
    path("docs/", include(docs_urls, namespace=docs_namespace)),
    # the pages of the single-page console. See smarter.apps.core.platform.console.app.
    path("login/", ConsoleAppView.as_view(), name=ConsoleReverseNames.login_view),
    # one doodle, e.g. 2026-11-03/latam/, as the sign-in page showed it: the dashboard's Newest Doodles link to it.
    path("doodles/<str:day>/<str:region>/", ConsoleAppView.as_view(), name=ConsoleReverseNames.doodle_view),
    # the SAM resource apps' pages are mounted below, by sam_app_urlpatterns().
    # the LLMTools pages were served under /plugin/. Bookmarks and published links still work.
    re_path(
        r"^plugin/(?P<rest>.*)$",
        RedirectView.as_view(url="/llm-tools/%(rest)s", permanent=True, query_string=True),
        name=f"{name_prefix}_plugin_redirect",
    ),
    path("register/", ConsoleAppView.as_view(), name=ConsoleReverseNames.register_view),
    path("workbench/", include(prompt_urls, namespace=prompt_workbench_namespace)),
    # -----------------------------------
    # password management
    # -----------------------------------
    path(
        "password-reset-request/",
        ConsoleAppView.as_view(),
        name=AccountReverseNames.ACCOUNT_PASSWORD_RESET_REQUEST,
    ),
    path(
        "password-reset-link/<uidb64>/<token>/",
        ConsoleAppView.as_view(),
        name=AccountReverseNames.PASSWORD_RESET_LINK,
    ),
    # -----------------------------------
    # static routes
    # -----------------------------------
    # a FileLibraryPlugin's link to one file, which records the open and redirects to it. See ADR-040.
    path("files/<str:token>/", FileLibraryFileView.as_view(), name=ConsoleReverseNames.file_library_file),
    # an image or a recording that the LLM made, which redirects to the file. See smarter.apps.backoffice.llmtool.media.
    path(
        "chat-media/<str:token>.<str:extension>",
        PromptMediaView.as_view(),
        name=ConsoleReverseNames.prompt_media,
    ),
    path("favicon.png", FaviconView.as_view(), name=f"{name_prefix}_favicon"),
    path("robots.txt", RobotsTxtView.as_view(), name=ConsoleReverseNames.robots_txt),
    path("sitemap.xml", SitemapXmlView.as_view(), name=ConsoleReverseNames.sitemap_xml),
    path("healthz/", HealthzView.as_view(), name=f"{name_prefix}_healthz"),
    path("readiness/", ReadinessView.as_view(), name=f"{name_prefix}_readiness"),
    path(CSP_REPORT_PATH.lstrip("/"), CspReportView.as_view(), name=ConsoleReverseNames.csp_report),
    # the web app manifest, from the platform's own origin, never the static files' CDN: a browser
    # resolves the manifest's start_url, "/", against the manifest's url, and ignores a start_url on
    # another origin than the page's. Its icons, /static/..., are then the pods' too. The policy's
    # default-src 'self' covers it, so it needs no manifest-src.
    path(
        "site.webmanifest",
        serve,
        {
            "path": "site.webmanifest",
            "document_root": settings.STATIC_ROOT,
        },
        name=ConsoleReverseNames.site_webmanifest,
    ),
    re_path(
        r"^apple-touch-icon\.png$",
        serve,
        {
            "path": "images/logo/apple-touch-icon.png",
            "document_root": settings.STATIC_ROOT,
        },
    ),
    re_path(
        r"^apple-touch-icon-precomposed\.png$",
        serve,
        {
            "path": "images/logo/apple-touch-icon.png",
            "document_root": settings.STATIC_ROOT,
        },
    ),
    # -----------------------------------
    # internationalization: the language menu posts to i18n/setlang/, which also remembers a
    # signed-in user's choice in their profiles, and every page
    # loads the React apps' message catalog (the djangojs domain) from jsi18n/.
    # -----------------------------------
    path("i18n/setlang/", set_language, name="set_language"),
    path("jsi18n/", JavaScriptCatalog.as_view(domain="djangojs"), name="javascript-catalog"),
    # -----------------------------------
    # routes for 3rd party apps
    # -----------------------------------
    path("social-auth/", include(social_django_urls, namespace="social_auth")),
]
"""The url patterns, to which the statements below add those of the enabled apps."""

SAM_APP_CONSOLE_URLS: list[SamAppUrls] = [
    SamAppUrls("app_connection_enable", "Connection", "connection/", connection_urls, connection_namespace),
    SamAppUrls("app_customdomain_enable", "CustomDomain", "customdomain/", customdomain_urls, customdomain_namespace),
    SamAppUrls("app_guardrail_enable", "Guardrail", "guardrail/", guardrail_urls, guardrail_namespace),
    SamAppUrls("app_interview_enable", "Interview", "interview/", interview_urls, interview_namespace),
    SamAppUrls("app_catalog_enable", "Catalog", "catalog/", catalog_urls, catalog_namespace),
    SamAppUrls("app_llmhost_enable", "LLMHost", "llmhost/", llmhost_urls, llmhost_namespace),
    SamAppUrls("app_llmtool_enable", "LLMTool", "llm-tools/", llmtool_urls, llmtool_namespace),
    SamAppUrls("app_llmtool_enable", "Extension", "extensions/", extension_urls, extension_urls.namespace),
    SamAppUrls("app_mcpclient_enable", "MCPClient", "mcpclient/", mcp_urls, mcp_namespace),
    SamAppUrls("app_orchestrator_enable", "Orchestrator", "orchestrator/", orchestrator_urls, orchestrator_namespace),
    SamAppUrls("app_provider_enable", "Provider", "provider/", provider_urls, provider_namespace),
    SamAppUrls("app_proxy_enable", "Proxy", "proxy/", proxy_urls, proxy_namespace),
    SamAppUrls("app_secret_enable", "Secret", "secret/", secret_urls, secret_namespace),
    SamAppUrls("app_storage_enable", "Storage", "storage/", storage_urls, storage_namespace),
    SamAppUrls("app_vectorsearch_enable", "VectorSearch", "vectorsearch/", vectorsearch_urls, vectorsearch_namespace),
    SamAppUrls("app_vectorstore_enable", "Vectorstore", "vectorstore/", vectorstore_urls, vectorstore_namespace),
]
"""
The web console pages of the SAM resource apps.

Each app's pages are mounted only if its setting, e.g. ``smarter_settings.app_guardrail_enable``, is True. See
:mod:`smarter.apps.core.platform.sam.apps`.
"""

urlpatterns += sam_app_urlpatterns(smarter_settings, SAM_APP_CONSOLE_URLS, "web console app")

# App Builder has no SAM kind, so its flag isn't one of the SAM apps'.
if smarter_settings.app_appbuilder_enable:
    urlpatterns += [path("app-builder/", include(appbuilder_urls, namespace=appbuilder_namespace))]

# LLMClients on their verified custom domains, which smarter.hosts doesn't match, are served by this
# urlconf. Deployed LLMClients' default hosts are served by smarter.urls.llmclients.
if app_is_enabled(get_sam_app("app_llmclient_enable"), smarter_settings):
    urlpatterns += [
        path("prompt/", browser_friendly(DefaultLLMClientApiView.as_view()), name=f"{name_prefix}_chat"),
        path("config/", browser_friendly(PromptConfigView.as_view()), name=f"{name_prefix}_config"),
        path("feedback/", browser_friendly(PromptFeedbackView.as_view()), name=f"{name_prefix}_feedback"),
        path(
            "transcription/",
            browser_friendly(PromptTranscriptionView.as_view()),
            name=f"{name_prefix}_transcription",
        ),
        path(
            "attachments/",
            browser_friendly(PromptAttachmentView.as_view()),
            name=f"{name_prefix}_attachments",
        ),
    ]

# mcdaniel 2026-01-20: converting static() to list(static(...)) to fix
# Sphinx doc build error: 'TypeError: can only concatenate list (not "static") to list
#
urlpatterns += list(static(settings.STATIC_URL, document_root=settings.STATIC_ROOT))

if smarter_settings.environment == SmarterEnvironments.LOCAL and smarter_settings.debug_mode and "test" not in sys.argv:
    import debug_toolbar

    urlpatterns += [
        path("__debug__/", include(debug_toolbar.urls)),
    ]
    logger.debug(
        "added debug_toolbar URLs to urlpatterns.",
    )


# Error pages that close their database connections. See smarter.lib.django.http.error_handlers.
handler400 = error_handlers.bad_request
"""The view of a ``400 Bad Request``."""

handler403 = error_handlers.permission_denied
"""The view of a ``403 Forbidden``."""

handler404 = error_handlers.page_not_found
"""The view of a ``404 Not Found``."""

handler500 = error_handlers.server_error
"""The view of a ``500 Internal Server Error``."""

__all__ = ["urlpatterns", "handler400", "handler403", "handler404", "handler500"]
