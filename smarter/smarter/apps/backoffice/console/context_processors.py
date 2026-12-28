# pylint: disable=W0613
"""
Django context processors of the platform's templates, and the links of the web console's sidebar.

A context processor adds variables to the context of every template that is rendered with a request. The settings
register these in ``TEMPLATES``:

- :func:`static_version`: ``STATIC_VERSION``, which versions the urls of static files;
- :func:`base`: ``dashboard``, who the user is, and which features are on;
- :func:`footer`: ``footer``, the links of the page's footer;
- :func:`cache_buster`: ``cache_buster``, only in the local environment.

The ``branding`` variable comes from the platform app: see
:func:`smarter.apps.core.platform.context_processors.branding`.

Two more functions are here, which aren't context processors:

- :func:`sidebar_context`: the urls of the sidebar's links, which the console's session api returns;
- :func:`cache_invalidations`: clears a user's caches after their resources changed.
"""

import sys
import time
from typing import TYPE_CHECKING, Optional, Union
from urllib.parse import urljoin

from cache_results import cache_results
from django.conf import settings
from django.templatetags.static import static
from pydantic import HttpUrl

from smarter.apps.backoffice.connection.urls import ConnectionReverseNames
from smarter.apps.backoffice.guardrail.urls import GuardrailReverseNames
from smarter.apps.backoffice.llmhost.urls import LLMHostReverseNames
from smarter.apps.backoffice.llmtool.extension.urls import ExtensionReverseNames
from smarter.apps.backoffice.llmtool.models import (
    PluginMeta,
)
from smarter.apps.backoffice.llmtool.urls import PluginReverseNames
from smarter.apps.backoffice.mcpclient.urls import MCPClientReverseNames
from smarter.apps.backoffice.orchestrator.urls import OrchestratorReverseNames
from smarter.apps.backoffice.prompt.urls import PromptReverseNames
from smarter.apps.backoffice.provider.urls import ProviderReverseNames
from smarter.apps.backoffice.proxy.urls import ProxyReverseNames
from smarter.apps.backoffice.storage.urls import StorageReverseNames
from smarter.apps.backoffice.vectorsearch.urls import VectorsearchReverseNames
from smarter.apps.backoffice.vectorstore.urls import VectorstoreReverseNames
from smarter.apps.core.account.caching import get_cached_avatar_url
from smarter.apps.core.account.models import (
    Account,
    UserProfile,
    get_resolved_user,
)
from smarter.apps.core.account.models.user_profile import DEFAULT_PROFILE_IMAGE
from smarter.apps.core.account.urls import AccountReverseNames
from smarter.apps.core.account.views.budget.urls import BudgetReverseNames
from smarter.apps.core.customdomain.urls import CustomDomainReverseNames
from smarter.apps.core.docs.urls import DocsReverseNames
from smarter.apps.core.drf.urls import AuthTokenReverseNames
from smarter.apps.core.infrastructure.urls import InfrastructureReverseNames
from smarter.apps.core.platform.sam.apps import app_is_enabled, get_sam_app
from smarter.apps.core.secret.urls import SecretReverseNames
from smarter.apps.frontoffice.appbuilder.urls import AppBuilderReverseNames
from smarter.apps.frontoffice.catalog.urls import CatalogReverseNames
from smarter.apps.frontoffice.interview.urls import InterviewReverseNames
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.conf import smarter_settings
from smarter.common.utils import snake_case
from smarter.lib import logging
from smarter.lib.django.shortcuts import reverse
from smarter.lib.typing import SmarterDictType

from .views.dropzone.urls import DropzoneReverseNames
from .views.terminal_emulator.names import (
    DashboardTerminalReverseNames,
)
from .views.urls import DashboardReverseNames

if TYPE_CHECKING:
    from django.http import HttpRequest


def is_sphinx_build():
    """
    Return whether Sphinx is building the documentation, i.e. its package is imported.

    :returns: True during a build.
    """

    return "sphinx" in sys.modules


logger = logging.getSmarterLogger(__name__)


def static_version(request):
    """
    Add the platform's version to the template context, to version static file urls.

    :param request: The request.
    :returns: ``{"STATIC_VERSION": <version>}``.
    """
    return {
        "STATIC_VERSION": smarter_settings.version,
    }


def console_reverse(*args: str) -> str:
    """
    Reverse a web console url name against ``settings.ROOT_URLCONF``.

    The console's session api, which returns the sidebar's links, may be called on any host, including a
    deployed LLMClient's host, which django-hosts serves with :mod:`smarter.urls.llmclients`. That urlconf has
    none of the console's names, so reversing against the active urlconf raises ``NoReverseMatch`` there.

    :param args: The namespaces and the view name, as for :func:`smarter.lib.django.shortcuts.reverse`.
    :returns: The url path of the console view.
    """
    return reverse(*args, urlconf=settings.ROOT_URLCONF)


@cache_results()
def sidebar_context() -> SmarterDictType:
    """
    Return the urls of the web console sidebar's links, reversed against ``settings.ROOT_URLCONF``.

    The SAM resource apps' lists, the manifest drop zone and the terminal are included only when their settings enable
    them. The result is cached.

    :returns: ``{"sidebar": {<link name>: <url>, ...}}``.
    """
    context = {
        "sidebar": {
            "dashboard": console_reverse(DashboardReverseNames.namespace, DashboardReverseNames.dashboard),
            "cli_activity": console_reverse(DashboardReverseNames.namespace, DashboardReverseNames.cli_activity),
            "reports": console_reverse(DashboardReverseNames.namespace, DashboardReverseNames.reports),
            "workbench": console_reverse(PromptReverseNames.namespace, PromptReverseNames.listview),
            "budgets": console_reverse(BudgetReverseNames.namespace, BudgetReverseNames.listview),
            "infrastructure_resources": console_reverse(
                InfrastructureReverseNames.namespace, InfrastructureReverseNames.listview
            ),
            "api_keys": console_reverse(AuthTokenReverseNames.namespace, AuthTokenReverseNames.listview),
            "example_manifests": console_reverse(DocsReverseNames.namespace, DocsReverseNames.example_manifests),
            "openapi": console_reverse(DocsReverseNames.namespace, DocsReverseNames.openapi),
            "json_schemas": console_reverse(DocsReverseNames.namespace, DocsReverseNames.json_schemas),
            # the session api gives these two to staff and superusers only. See smarter.apps.backoffice.console.session.views.sidebar().
            "account": console_reverse(AccountReverseNames.namespace, AccountReverseNames.account),
            "users": console_reverse(AccountReverseNames.namespace, AccountReverseNames.users),
            "admin": "/admin/",  # FIX ME
        }
    }
    # the SAM resource apps' lists, each only while its app is enabled. See smarter.apps.core.platform.sam.apps.
    sam_app_links = [
        ("llmhost", "app_llmhost_enable", (LLMHostReverseNames.namespace, LLMHostReverseNames.listview)),
        ("llmhostcompute", "app_llmhost_enable", (LLMHostReverseNames.namespace, LLMHostReverseNames.compute_listview)),
        ("mcpclients", "app_mcpclient_enable", (MCPClientReverseNames.namespace, MCPClientReverseNames.listview)),
        (
            "orchestrators",
            "app_orchestrator_enable",
            (OrchestratorReverseNames.namespace, OrchestratorReverseNames.listview),
        ),
        ("providers", "app_provider_enable", (ProviderReverseNames.namespace, ProviderReverseNames.listview)),
        ("plugins", "app_llmtool_enable", (PluginReverseNames.namespace, PluginReverseNames.listview)),
        ("extensions", "app_llmtool_enable", (ExtensionReverseNames.namespace, ExtensionReverseNames.listview)),
        ("approvals", "app_llmtool_enable", (PluginReverseNames.namespace, PluginReverseNames.approvals)),
        ("connections", "app_connection_enable", (ConnectionReverseNames.namespace, ConnectionReverseNames.listview)),
        ("guardrails", "app_guardrail_enable", (GuardrailReverseNames.namespace, GuardrailReverseNames.listview)),
        ("secrets", "app_secret_enable", (SecretReverseNames.namespace, SecretReverseNames.listview)),
        ("interviews", "app_interview_enable", (InterviewReverseNames.namespace, InterviewReverseNames.listview)),
        ("databases", "app_storage_enable", (StorageReverseNames.namespace, StorageReverseNames.database_listview)),
        ("file_stores", "app_storage_enable", (StorageReverseNames.namespace, StorageReverseNames.file_store_listview)),
        ("catalogs", "app_catalog_enable", (CatalogReverseNames.namespace, CatalogReverseNames.listview)),
        (
            "vectorsearches",
            "app_vectorsearch_enable",
            (VectorsearchReverseNames.namespace, VectorsearchReverseNames.listview),
        ),
        (
            "custom_domains",
            "app_customdomain_enable",
            (CustomDomainReverseNames.namespace, CustomDomainReverseNames.listview),
        ),
        ("proxies", "app_proxy_enable", (ProxyReverseNames.namespace, ProxyReverseNames.listview)),
        # the Prompt Passthrough page sends through a Proxy, so it is the Proxy app's.
        ("prompt_passthrough", "app_proxy_enable", (ProxyReverseNames.namespace, ProxyReverseNames.passthrough)),
        (
            "vectorstores",
            "app_vectorstore_enable",
            (VectorstoreReverseNames.namespace, VectorstoreReverseNames.listview),
        ),
    ]
    for link_name, setting, url_name in sam_app_links:
        sam_app = get_sam_app(setting)
        if not app_is_enabled(sam_app, smarter_settings):
            continue
        context["sidebar"][link_name] = console_reverse(*url_name)
    if smarter_settings.app_appbuilder_enable:
        context["sidebar"]["app_builder"] = console_reverse(
            AppBuilderReverseNames.namespace, AppBuilderReverseNames.projects
        )
    if smarter_settings.app_console_manifest_dropzone_enable:
        context["sidebar"]["manifest_drop_zone"] = console_reverse(
            DashboardReverseNames.namespace,
            DropzoneReverseNames.namespace,
            DropzoneReverseNames.dropzone,
        )
    if smarter_settings.app_console_terminal_enable:
        # the session api gives it to superusers only. See smarter.apps.backoffice.console.session.views.sidebar().
        context["sidebar"]["terminal"] = console_reverse(
            DashboardReverseNames.namespace,
            DashboardTerminalReverseNames.namespace,
            DashboardTerminalReverseNames.terminal_emulator_view,
        )
    return context


def base(request: "HttpRequest") -> SmarterDictType:
    """
    Add the ``dashboard`` variable to the context of every template.

    It says who the user is, and which features are on. An anonymous visitor gets placeholders in place of a name and an
    email address. The variables are cached per user, except for ``profile_image_url``, so that a new profile image
    shows at once.

    .. code-block:: html+django

        {{ dashboard.product_name }}
        {% if dashboard.is_proxy_enabled %}...{% endif %}

    :param request: The request.
    :returns: ``{"dashboard": {...}}``.
    """
    user = None
    user_profile: Optional[UserProfile] = None
    resolved_user = None
    if hasattr(request, "user"):
        user = request.user
        resolved_user = get_resolved_user(user)
        if resolved_user and getattr(resolved_user, "is_authenticated", False):
            user_profile = UserProfile.get_cached_object(user=resolved_user)  # type: ignore
        else:
            user = None

    @cache_results()
    @snake_case()
    def get_cached_context(username: Optional[str]) -> SmarterDictType:
        """
        Return the part of the context that is cached, which depends only on the user and the platform's settings.

        :param username: The user's username, which is the cache key.
        :returns: ``{"dashboard": {...}}``, without ``profile_image_url``.
        """
        user_email = "anonymous@mail.edu"
        username = "anonymous"
        if user_profile and user_profile.user.is_authenticated:
            try:
                user_email = user_profile.user.email
                username = user_profile.user.username
            except AttributeError:
                # technically, this is supposed to be impossible due to the is_authenticated check
                pass

        cached_context = {
            "dashboard": {
                "user_email": user_email,
                "username": username,
                "is_proxy_enabled": smarter_settings.app_proxy_enable,
                "is_vectorstore_enabled": smarter_settings.app_vectorstore_enable,
                "is_file_drop_zone_enabled": smarter_settings.app_console_manifest_dropzone_enable,
                "first_name": (user_profile.user.first_name if user_profile and user_profile.user.first_name else ""),
                "last_name": (user_profile.user.last_name if user_profile and user_profile.user.last_name else ""),
                "product_name": smarter_settings.platform_branding_product_name,
            }
        }
        # the context has the user's name and email address, so its contents are not logged.
        logger.debug("cached dashboard context for %s", resolved_user)
        return cached_context

    context = get_cached_context(username=resolved_user.username if resolved_user else "missing")  # type: ignore[assignment]
    # not cached with the rest, so that a newly uploaded profile image shows at once. get_cached_avatar_url() has its own cache.
    profile_image_url = (
        get_cached_avatar_url(user_id=user_profile.user_id)  # pyright: ignore[reportAttributeAccessIssue]
        if user_profile
        else static(DEFAULT_PROFILE_IMAGE)
    )
    context = {
        **context,
        "dashboard": {
            **context["dashboard"],
            "profile_image_url": profile_image_url,
        },
    }
    return context


@snake_case()
def footer(request: "HttpRequest") -> dict[str, dict[str, Optional[Union[str, HttpUrl]]]]:
    """
    Add the ``footer`` variable to the context of every template: the links of the page's footer.

    .. code-block:: html+django

        <a href="{{ footer.legal_url }}">Legal</a>

    The links are derived from the platform's marketing site, except for ``contact_url``, which is fixed.

    :param request: The request, not used.
    :returns: ``{"footer": {...}}``, whose keys are ``about_url``, ``support_url``, ``legal_url``, ``plans_url`` and
        ``contact_url``.
    """
    context = {
        "footer": {
            "about_url": smarter_settings.platform_branding_marketing_site_url,
            "support_url": smarter_settings.platform_branding_marketing_site_url,
            "legal_url": urljoin(str(smarter_settings.platform_branding_marketing_site_url), "legal"),
            "plans_url": smarter_settings.platform_branding_marketing_site_url,
            "contact_url": "https://lawrencemcdaniel.com/contact/",
        }
    }
    return context


@snake_case()
def cache_buster(request) -> SmarterDictType:
    """
    Add the ``cache_buster`` variable, which differs on each page load, to the context of every template.

    As the query string of a static file's url, it makes the browser download the file again rather than use its cached
    copy, so that a developer sees each change. Only the settings of the local environment register it.

    .. code-block:: html+django

        <script src="{% static 'main.js' %}?{{ cache_buster }}"></script>

    :param request: The request, not used.
    :returns: ``{"cache_buster": "v=<timestamp>"}``.
    """
    return {"cache_buster": "v=" + str(time.time())}


def cache_invalidations(user_profile: Optional[UserProfile]) -> None:
    """
    Clear a user's cached account, profile, plugins and LLMClients, after their resources changed.

    :func:`~smarter.apps.backoffice.console.receivers.cache_invalidation_receiver` calls it for each
    ``cache_invalidate`` signal.

    :param user_profile: The user's profile. Without it, nothing is cleared, and a warning is logged.
    """
    if not user_profile:
        logger.warning(
            "called without user_profile. No caches will be invalidated.",
            prefix_format=logging.SmarterFormattedText.BOLD_DARK_BLUE,
        )
        return

    logger.debug("called for %s", user_profile, prefix_format=logging.SmarterFormattedText.BOLD_DARK_BLUE)

    ###########################################################################
    # resource invalidations
    ###########################################################################
    if user_profile:
        Account.get_cached_object(invalidate=True, pk=user_profile.account.id)
        UserProfile.get_cached_object(invalidate=True, pk=user_profile.id)  # type: ignore
        PluginMeta.get_cached_plugins_for_user_profile_id(invalidate=True, user_profile_id=user_profile.id)  # type: ignore
        LLMClient.get_cached_objects(invalidate=True, user_profile=user_profile)  # type: ignore
