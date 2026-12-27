"""
The kinds of Smarter Application Manifest (SAM), and the icon by which people recognize each one.

Everything that a person creates on Smarter has a kind: an ``LLMClient``, a ``Secret``, a ``Budget``. The web console
shows an icon for it, for example in the diagram of an LLMClient's architecture. Code that has a row from the database
often needs to know its kind as well, in order to find the broker that can describe or delete it.

**What it provides**

- :class:`~smarter_types.kinds.SAMKinds` is the list of the kinds. It is defined in the
  `smarter-types <https://docs.smarter-types.smarter.sh/>`__ package, which the platform shares with its Python SDK, and
  is imported from here by the platform's code.
- :func:`sam_kind_icon` returns the icon of a kind, from :data:`SAM_KIND_ICONS`.
- :func:`current_kind` returns the name that replaces a deprecated kind's, and :func:`names_of_kind` every name of a
  kind.
- :func:`kind_of_instance` returns the kind of a resource, and :func:`model_has_kind` tells whether a model's rows have
  one.

**How to add a kind**

1. Add it to ``SAMKinds`` in smarter-types, with its place in
   :meth:`~smarter_types.kinds.SAMKinds.apply_order`, the order in which manifests of several kinds are applied.
2. Give it an icon of its own in :data:`SAM_KIND_ICONS`.
3. If the web console has a manifest page for it, add its prefix to :data:`KIND_BY_RECORD_LOCATOR_PREFIX`.

The broker of a kind is in :mod:`smarter.apps.core.platform.sam.registry`, and its feature flag in
:mod:`smarter.apps.core.platform.sam.apps`.
"""

from typing import Optional, Union

from django.db import models
from smarter_types import SAMKinds

from smarter.lib.manifest.record_locator import record_locator_prefix

SAM_KIND_ICON_DEFAULT = "abstract-26"
"""The icon of a kind that has none of its own in :data:`SAM_KIND_ICONS`, e.g. an Extension, which isn't a SAM kind."""

SAM_KIND_ICONS: dict[str, str] = {
    # plugins
    SAMKinds.STATIC_PLUGIN_V2.value: "document",
    SAMKinds.STATIC_PLUGIN.value: "document",
    SAMKinds.API_PLUGIN.value: "code",
    SAMKinds.SKILL_PLUGIN.value: "wrench",
    SAMKinds.SQL_PLUGIN.value: "file-sheet",
    SAMKinds.WEBSEARCH_PLUGIN.value: "magnifier",
    SAMKinds.IMAGE_SEARCH_PLUGIN.value: "picture",
    SAMKinds.FILE_LIBRARY_PLUGIN.value: "folder",
    # connections
    SAMKinds.API_CONNECTION.value: "router",
    SAMKinds.SQL_CONNECTION.value: "data",
    # an app's own data
    SAMKinds.DATABASE.value: "disk",
    SAMKinds.FILE_STORE.value: "archive",
    # account resources
    SAMKinds.ACCOUNT.value: "bank",
    SAMKinds.AUTH_TOKEN_V2.value: "key",
    SAMKinds.AUTH_TOKEN.value: "key",
    SAMKinds.BUDGET.value: "wallet",
    SAMKinds.USER.value: "profile-circle",
    SAMKinds.SECRET.value: "lock-2",
    SAMKinds.GUARDRAIL.value: "shield-tick",
    # prompt resources
    SAMKinds.PROMPT.value: "message-text-2",
    SAMKinds.LLM_CLIENT.value: "artificial-intelligence",
    SAMKinds.CUSTOM_DOMAIN.value: "share",
    SAMKinds.CATALOG.value: "shop",
    SAMKinds.INTERVIEW.value: "questionnaire-tablet",
    SAMKinds.LLM_HOST.value: "technology-4",
    SAMKinds.LLM_HOST_COMPUTE.value: "cube-3",
    SAMKinds.MCP_CLIENT.value: "switch",
    SAMKinds.ORCHESTRATOR.value: "category",
    # provider, proxy and vectorstore resources
    SAMKinds.PROVIDER.value: "cloud",
    SAMKinds.PROXY.value: "exit-right-corner",
    SAMKinds.VECTORSEARCH.value: "filter-search",
    SAMKinds.VECTORSTORE.value: "cube-2",
}
"""
The icon of each SAM kind in the web console.

Each value is the name of a `Keen Icons <https://keenthemes.com/keenicons>`__ icon, without its ``ki-`` prefix. The
console's global stylesheet provides the icons, e.g. ``<i class="ki-outline ki-lock-2"></i>`` for a Secret. Each kind
has its own, except that a deprecated kind has that of the kind that replaces it. See :func:`sam_kind_icon`.
"""


def sam_kind_icon(kind: Union[str, SAMKinds]) -> str:
    """
    Return the web console's icon of a kind of resource, e.g. for the cards of an LLMClient's architecture.

    The icon is a `Keen Icons <https://keenthemes.com/keenicons>`__ name, without its ``ki-`` prefix, which
    the web console's global stylesheet provides.

    .. code-block:: python

        sam_kind_icon(SAMKinds.SECRET)  # "lock-2", i.e. <i class="ki-outline ki-lock-2"></i>
        sam_kind_icon("sqlplugin")  # "file-sheet"
        sam_kind_icon("Extension")  # "abstract-26", the default: an Extension isn't a SAM kind

    :param kind: The kind, as a member or its value, in any case.
    :type kind: Union[str, SAMKinds]
    :returns: The icon's name, or :data:`SAM_KIND_ICON_DEFAULT` for a kind that isn't a SAM kind.
    :rtype: str
    """
    value = kind.value if isinstance(kind, SAMKinds) else str(kind)
    icons = {key.lower(): icon for key, icon in SAM_KIND_ICONS.items()}
    return icons.get(value.lower(), SAM_KIND_ICON_DEFAULT)


KIND_BY_RECORD_LOCATOR_PREFIX: dict[str, str] = {
    "apiconnection": "ApiConnection",
    "budget": "Budget",
    "catalog": "Catalog",
    "customdomain": "CustomDomain",
    "database": "Database",
    "filestore": "FileStore",
    "guardrail": "Guardrail",
    "interview": "Interview",
    "llmclient": "LLMClient",
    "llmhost": "LLMHost",
    "llmhostcompute": "LLMHostCompute",
    "mcpclient": "MCPClient",
    "orchestrator": "Orchestrator",
    "provider": "Provider",
    "proxy": "Proxy",
    "secret": "Secret",
    "smarterauthtoken": "AuthToken",
    "sqlconnection": "SqlConnection",
    "vectorsearch": "Vectorsearch",
    "vectorstoremeta": "Vectorstore",
}
"""
The SAM kind of the resources of each record locator prefix that has a manifest page.

A plugin's kind is its own ``kind`` field, so its prefix isn't here. A test checks the map against
:func:`smarter.apps.backoffice.console.console_pages.console_paths`.
"""


def current_kind(kind: str) -> str:
    """
    Return the current name of a kind: for a deprecated kind, the kind that replaces it.

    A deprecated kind and its replacement declare the same resource, so compare two kinds by their current names.

    .. code-block:: python

        current_kind("Plugin")  # "StaticPlugin"
        current_kind("Secret")  # "Secret"

    :param kind: The kind, as a manifest spells it.
    :type kind: str
    :returns: The current name, or ``kind`` itself if it isn't deprecated, or isn't a SAM kind.
    :rtype: str
    """
    for deprecated_kind, deprecation in SAMKinds.deprecations().items():
        if deprecated_kind.value == kind:
            return deprecation.replaced_by.value
    return kind


def names_of_kind(kind: str) -> tuple[str, ...]:
    """
    Return every name of a kind: its current name, then its deprecated ones.

    Use it to find rows that store a kind, because an older row may have a deprecated name.

    .. code-block:: python

        names_of_kind("Plugin")  # ("StaticPlugin", "Plugin")
        names_of_kind("Secret")  # ("Secret",)

    :param kind: The kind, by any of its names.
    :type kind: str
    :returns: The names.
    :rtype: tuple[str, ...]
    """
    current = current_kind(kind)
    names = [current]
    for deprecated_kind, deprecation in SAMKinds.deprecations().items():
        if deprecation.replaced_by.value == current:
            names.append(deprecated_kind.value)
    return tuple(names)


def kind_of_instance(instance: models.Model) -> Optional[str]:
    """
    Return a resource's SAM kind: its own ``kind`` field, as a plugin has, or its model's.

    :param instance: The resource's Django ORM instance.
    :type instance: models.Model
    :returns: The kind, e.g. ``Guardrail``, or None for a model that has no manifest page.
    :rtype: Optional[str]
    """
    own_kind = getattr(instance, "kind", None)
    own_kind = getattr(own_kind, "value", own_kind)
    if isinstance(own_kind, str) and own_kind:
        return own_kind
    return KIND_BY_RECORD_LOCATOR_PREFIX.get(record_locator_prefix(type(instance)))


def model_has_kind(model: type[models.Model]) -> bool:
    """
    Return whether a model's rows are SAM resources, which have a kind, a broker and a manifest.

    A model's rows have a kind when its record locator prefix is in :data:`KIND_BY_RECORD_LOCATOR_PREFIX`, or when
    each row has its own ``kind``, a field or a property, as a plugin's PluginMeta has (see :func:`kind_of_instance`).

    :param model: The Django model.
    :type model: type[models.Model]
    :returns: True if its rows have a kind.
    :rtype: bool
    """
    prefix = record_locator_prefix(model)
    if prefix in KIND_BY_RECORD_LOCATOR_PREFIX:
        return True
    return hasattr(model, "kind")


__all__ = [
    "KIND_BY_RECORD_LOCATOR_PREFIX",
    "SAM_KIND_ICONS",
    "SAM_KIND_ICON_DEFAULT",
    "SAMKinds",
    "current_kind",
    "kind_of_instance",
    "model_has_kind",
    "names_of_kind",
    "sam_kind_icon",
]
