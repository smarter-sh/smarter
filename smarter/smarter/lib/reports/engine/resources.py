"""
The resources that a usage report names by their record locators: Providers, LLMClients, Proxies, Guardrails, tools.

A charge, and a journal entry, name a resource by its record locator, e.g. ``llmclient-rc2x``: its model's name,
lower-cased, and its hashed id. :func:`resolve_resources` turns many of them into a kind, an id and a name, in one
query per kind. The models are looked up by app label, not imported, so that this module depends on none of the
apps whose resources it names.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Optional

from django.apps import apps

from smarter.apps.account.reports.charges import locator_id

RESOURCE_MODELS: dict[str, tuple[str, str, str]] = {
    "customdomain": ("customdomain", "CustomDomain", "name"),
    "extension": ("llmtool", "Extension", "display_name"),
    "guardrail": ("guardrail", "Guardrail", "name"),
    "llmclient": ("llmclient", "LLMClient", "name"),
    "mcpclient": ("mcpclient", "MCPClient", "name"),
    "pluginmeta": ("llmtool", "PluginMeta", "name"),
    "provider": ("provider", "Provider", "name"),
    "proxy": ("proxy", "Proxy", "name"),
    "vectorsearch": ("vectorsearch", "Vectorsearch", "name"),
}
"""Each kind that a report may name, by its record locator prefix: its app label, model and name field."""

TOOL_KINDS = ("pluginmeta", "mcpclient", "extension", "vectorsearch")
"""The kinds of resource that an LLM calls as a tool, whose charges are of type plugin or tool."""


@dataclass
class ResolvedResource:
    """A resource that a record locator names."""

    kind: str
    resource_id: Optional[int]
    name: str


def kind_of(record_locator: str) -> str:
    """
    The kind of resource that a record locator names: its prefix.

    :param record_locator: The locator, e.g. ``llmclient-rc2x``.
    :returns: The prefix, e.g. ``llmclient``, or empty if it has none.
    """
    prefix, separator, _ = record_locator.partition("-")
    if not separator:
        return ""
    return prefix


def resolve_resources(record_locators: Iterable[Optional[str]]) -> dict[str, ResolvedResource]:
    """
    The kind, id and name of the resources that some record locators name, in one query per kind.

    :param record_locators: The locators; None and empty ones are skipped.
    :returns: Each locator's resource. A deleted resource has a null id and an empty name; a kind that isn't in
        :data:`RESOURCE_MODELS` has neither.
    """
    ids: dict[str, list[int]] = {}
    found_ids: dict[str, Optional[int]] = {}
    for record_locator in record_locators:
        if not record_locator or record_locator in found_ids:
            continue
        kind = kind_of(record_locator)
        if kind not in RESOURCE_MODELS:
            found_ids[record_locator] = None
            continue
        app_label, model_name, _ = RESOURCE_MODELS[kind]
        model_class = apps.get_model(app_label, model_name)
        resource_id = locator_id(model_class, record_locator)
        found_ids[record_locator] = resource_id
        if resource_id is not None:
            ids.setdefault(kind, []).append(resource_id)
    names: dict[tuple[str, int], str] = {}
    for kind, kind_ids in ids.items():
        app_label, model_name, name_field = RESOURCE_MODELS[kind]
        model_class = apps.get_model(app_label, model_name)
        rows = model_class.objects.filter(id__in=kind_ids).values("id", name_field)
        for row in rows:
            names[(kind, row["id"])] = row[name_field] or ""
    retval: dict[str, ResolvedResource] = {}
    for record_locator, resource_id in found_ids.items():
        kind = kind_of(record_locator)
        if resource_id is None or (kind, resource_id) not in names:
            retval[record_locator] = ResolvedResource(kind=kind, resource_id=None, name="")
            continue
        retval[record_locator] = ResolvedResource(kind=kind, resource_id=resource_id, name=names[(kind, resource_id)])
    return retval


__all__ = ["RESOURCE_MODELS", "TOOL_KINDS", "ResolvedResource", "kind_of", "resolve_resources"]
