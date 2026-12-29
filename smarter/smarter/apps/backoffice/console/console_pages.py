"""
The web console's pages of a resource: its manifest page, and the api of its detail.

Each kind of resource has a page in the web console that shows its manifest, in the manifest editor,
where it can be changed. Most are addressed by the hashed id that ends the resource's record locator
(see :mod:`smarter.lib.manifest.record_locator`), so that a record locator is enough to build the url
of the resource's manifest page, without a database query:

.. code-block:: python

    from smarter.apps.backoffice.console.console_pages import console_url

    console_url("llmclient-rMTAwMDAxMwx")
    # '/workbench/llm-clients/rMTAwMDAxMwx/manifest/'

The exceptions are an api key (:class:`smarter.apps.core.drf.models.SmarterAuthToken`), whose record
locator ends with its ``key_id``, and an Extension, whose page is addressed by its slug, which is
read from the database.

A resource's detail, which a web console list opens when one of its rows is chosen, is at
:func:`resource_detail_url`.
"""

import functools
from collections.abc import Mapping
from types import MappingProxyType
from typing import Callable, Optional

from django.conf import settings
from django.urls import NoReverseMatch

from smarter.lib import logging
from smarter.lib.django.shortcuts import reverse
from smarter.lib.manifest.record_locator import (
    parse_record_locator,
    record_locator_prefix,
)

logger = logging.getSmarterLogger(__name__)

ConsolePath = Callable[[str], Optional[str]]
"""Builds the path of a resource's web console page from the part of its record locator after the prefix."""


def by_hashed_id(namespace: str, name: str) -> ConsolePath:
    """
    Return a :data:`ConsolePath` for a page whose url has the resource's ``hashed_id``.

    :param namespace: The url namespace, e.g. ``GuardrailReverseNames.namespace``.
    :param name: The url name, e.g. ``GuardrailReverseNames.detailview``.
    :returns: The function.
    """

    def path(hashed_id: str) -> Optional[str]:
        """
        Return the path of one resource's page.

        :param hashed_id: The resource's ``hashed_id``.
        :returns: The path, in the web console's url configuration.
        """
        return reverse(f"{namespace}:{name}", kwargs={"hashed_id": hashed_id}, urlconf=settings.ROOT_URLCONF)

    return path


@functools.cache
def console_paths() -> Mapping[str, ConsolePath]:
    """
    Return the web console manifest page of each kind of resource that has one, by record locator prefix.

    The mapping is built once per process, because a dependency tree looks up a page for each of its nodes. It holds
    functions, which reverse their urls when they are called, so it never goes stale.

    An LLMClient's is its manifest page, not the Prompt Engineer's Workbench, so that every kind's page is one where its
    manifest can be edited. An Extension, which has no manifest, has its own page.

    The views are imported here, not at module level, because the url modules import the apps' views, which import the
    manifest brokers, which import the dashboard's modules.

    :returns: A :data:`ConsolePath` for each record locator prefix, read-only because it is shared.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.connection.models import ApiConnection, SqlConnection
    from smarter.apps.backoffice.connection.urls import ConnectionReverseNames
    from smarter.apps.backoffice.guardrail.models import Guardrail
    from smarter.apps.backoffice.guardrail.urls import GuardrailReverseNames
    from smarter.apps.backoffice.llmhost.models import LLMHost, LLMHostCompute
    from smarter.apps.backoffice.llmhost.urls import LLMHostReverseNames
    from smarter.apps.backoffice.llmtool.extension.views import (
        detail_url as extension_detail_url,
    )
    from smarter.apps.backoffice.llmtool.models import Extension, PluginMeta
    from smarter.apps.backoffice.llmtool.urls import PluginReverseNames
    from smarter.apps.backoffice.mcpclient.models import MCPClient
    from smarter.apps.backoffice.mcpclient.urls import MCPClientReverseNames
    from smarter.apps.backoffice.orchestrator.models import Orchestrator
    from smarter.apps.backoffice.orchestrator.urls import OrchestratorReverseNames
    from smarter.apps.backoffice.prompt.urls import PromptReverseNames
    from smarter.apps.backoffice.provider.models import Provider
    from smarter.apps.backoffice.provider.urls import ProviderReverseNames
    from smarter.apps.backoffice.proxy.models import Proxy
    from smarter.apps.backoffice.proxy.urls import ProxyReverseNames
    from smarter.apps.backoffice.storage.models import Database, FileStore
    from smarter.apps.backoffice.storage.urls import StorageReverseNames
    from smarter.apps.backoffice.vectorsearch.models import Vectorsearch
    from smarter.apps.backoffice.vectorsearch.urls import VectorsearchReverseNames
    from smarter.apps.backoffice.vectorstore.models import VectorstoreMeta
    from smarter.apps.backoffice.vectorstore.urls import VectorstoreReverseNames
    from smarter.apps.core.account.models import Budget
    from smarter.apps.core.account.views.budget.urls import BudgetReverseNames
    from smarter.apps.core.customdomain.models import CustomDomain
    from smarter.apps.core.customdomain.urls import CustomDomainReverseNames
    from smarter.apps.core.drf.models import SmarterAuthToken
    from smarter.apps.core.drf.urls import AuthTokenReverseNames
    from smarter.apps.core.secret.models import Secret
    from smarter.apps.core.secret.urls import SecretReverseNames
    from smarter.apps.frontoffice.catalog.models import Catalog
    from smarter.apps.frontoffice.catalog.urls import CatalogReverseNames
    from smarter.apps.frontoffice.interview.models import Interview
    from smarter.apps.frontoffice.interview.urls import InterviewReverseNames
    from smarter.apps.frontoffice.llmclient.models import LLMClient

    def auth_token_path(key_id: str) -> Optional[str]:
        """
        Return the path of an API key's page, whose url has the key's id rather than a ``hashed_id``.

        :param key_id: The key's id.
        :returns: The path, in the web console's url configuration.
        """
        return reverse(
            f"{AuthTokenReverseNames.namespace}:{AuthTokenReverseNames.detailview}",
            kwargs={"authtoken_id": key_id},
            urlconf=settings.ROOT_URLCONF,
        )

    def extension_path(hashed_id: str) -> Optional[str]:
        """
        Return the path of an extension's page, whose url has the extension's slug.

        :param hashed_id: The extension's ``hashed_id``.
        :returns: The path, or None if there is no such extension.
        """
        extension_id = Extension.id_from_hashed_id(hashed_id)
        if extension_id is None:
            return None
        slug = Extension.objects.filter(pk=extension_id).values_list("slug", flat=True).first()
        return extension_detail_url(slug) if slug else None

    pages: dict[type, ConsolePath] = {
        ApiConnection: by_hashed_id(ConnectionReverseNames.namespace, ConnectionReverseNames.api_detailview),
        Budget: by_hashed_id(BudgetReverseNames.namespace, BudgetReverseNames.detailview),
        Catalog: by_hashed_id(CatalogReverseNames.namespace, CatalogReverseNames.detailview),
        Database: by_hashed_id(StorageReverseNames.namespace, StorageReverseNames.database_detailview),
        Extension: extension_path,
        FileStore: by_hashed_id(StorageReverseNames.namespace, StorageReverseNames.file_store_detailview),
        Guardrail: by_hashed_id(GuardrailReverseNames.namespace, GuardrailReverseNames.detailview),
        Interview: by_hashed_id(InterviewReverseNames.namespace, InterviewReverseNames.detailview),
        LLMClient: by_hashed_id(PromptReverseNames.namespace, PromptReverseNames.manifest_by_hashed_id),
        CustomDomain: by_hashed_id(CustomDomainReverseNames.namespace, CustomDomainReverseNames.detailview),
        LLMHost: by_hashed_id(LLMHostReverseNames.namespace, LLMHostReverseNames.detailview),
        LLMHostCompute: by_hashed_id(LLMHostReverseNames.namespace, LLMHostReverseNames.compute_detailview),
        MCPClient: by_hashed_id(MCPClientReverseNames.namespace, MCPClientReverseNames.detailview),
        Orchestrator: by_hashed_id(OrchestratorReverseNames.namespace, OrchestratorReverseNames.detailview),
        PluginMeta: by_hashed_id(PluginReverseNames.namespace, PluginReverseNames.detailview),
        Provider: by_hashed_id(ProviderReverseNames.namespace, ProviderReverseNames.detailview),
        Proxy: by_hashed_id(ProxyReverseNames.namespace, ProxyReverseNames.detailview),
        Secret: by_hashed_id(SecretReverseNames.namespace, SecretReverseNames.detailview),
        SmarterAuthToken: auth_token_path,
        SqlConnection: by_hashed_id(ConnectionReverseNames.namespace, ConnectionReverseNames.sql_detailview),
        Vectorsearch: by_hashed_id(VectorsearchReverseNames.namespace, VectorsearchReverseNames.detailview),
        VectorstoreMeta: by_hashed_id(VectorstoreReverseNames.namespace, VectorstoreReverseNames.detailview),
    }
    paths = {record_locator_prefix(model_class): path for model_class, path in pages.items()}
    return MappingProxyType(paths)


def console_url(record_locator: Optional[str]) -> Optional[str]:
    """
    Return the path of a resource's manifest page in the web console, from its record locator.

    It is a path, not an absolute url, because the web console's own pages use it. A kind of resource that has no page,
    e.g. a Prompt, or a page that this platform does not serve, e.g. the Proxy pages while proxies are turned off, has
    none.

    .. code-block:: python

        console_url("guardrail-rNQx")
        # '/guardrail/guardrails/rNQx/'

    :param record_locator: The resource's record locator, e.g. ``llmclient-rMTAwMDAxMwx``.
    :returns: The path, or None.
    """
    if not record_locator:
        return None
    try:
        prefix, rest = parse_record_locator(record_locator)
    except ValueError as e:
        logger.warning("%s", e)
        return None
    path = console_paths().get(prefix)
    if path is None:
        return None
    try:
        return path(rest)
    except NoReverseMatch as e:
        logger.debug("no web console page for %s: %s", record_locator, e)
        return None


def resource_detail_url(kind: Optional[str], record_locator: Optional[str]) -> Optional[str]:
    """
    Return the url of a resource's detail, from its kind and record locator.

    The list api serializers (:class:`smarter.apps.core.account.serializers.MetaDataWithOwnershipModelSerializer`) and
    the REST api's contract models send it as ``detailUrl``. :mod:`smarter.apps.backoffice.console.resource_detail`
    answers it.

    .. code-block:: python

        resource_detail_url("Guardrail", "guardrail-rMTAwx")
        # '/api/web/console/resource/Guardrail/guardrail-rMTAwx/'

    :param kind: The resource's SAM kind, e.g. ``Guardrail``.
    :param record_locator: The resource's record locator.
    :returns: The url, or None if either is missing.
    """
    # the dashboard's urls import views that import the serializers. pylint: disable=import-outside-toplevel
    from .views.api.urls import (
        ConsoleApiReverseNames,
    )

    if not kind or not record_locator:
        return None
    return reverse(
        f"{ConsoleApiReverseNames.namespace}:{ConsoleApiReverseNames.resource_detail}",
        kwargs={"kind": str(kind), "record_locator": record_locator},
        urlconf=settings.ROOT_URLCONF,
    )


def budget_series_url(resource_locator: str) -> str:
    """
    Return the url of a budgeted resource's spending series, which the Budget list page charts.

    .. code-block:: python

        budget_series_url("guardrail-rMTAwx")
        # '/api/web/console/budgets/guardrail-rMTAwx/series/'

    :param resource_locator: The resource's locator, as the budget's resource constraint holds it.
    :returns: The url.
    """
    # the dashboard's urls import views that import the serializers. pylint: disable=import-outside-toplevel
    from .views.api.urls import (
        ConsoleApiReverseNames,
    )

    series_name = f"{ConsoleApiReverseNames.namespace}:{ConsoleApiReverseNames.budget_series}"
    retval = reverse(series_name, kwargs={"resource_locator": resource_locator}, urlconf=settings.ROOT_URLCONF)
    return retval


__all__ = [
    "ConsolePath",
    "budget_series_url",
    "by_hashed_id",
    "console_paths",
    "console_url",
    "resource_detail_url",
]
