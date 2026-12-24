"""
The resources that a usage report names by their record locators: Providers, LLMClients, Proxies, Guardrails, tools.

A charge, and a journal entry, name a resource by its record locator, e.g. ``llmclient-rc2x``: its model's name,
lower-cased, and its hashed id. :func:`resolve_resources` turns many of them into a kind, an id and a name, in one
query per kind. The models are looked up by app label, not imported, so that this module depends on none of the
apps whose resources it names. A cli command may act on any kind of resource, e.g. a Secret or a Budget: a kind that
isn't in :data:`RESOURCE_MODELS` is found among every model that has record locators (:func:`locator_models`), and
a Smarter API key, whose locator ends with its key id, by that.
"""

import functools
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Optional

from django.apps import apps
from django.db.models import Model

from smarter.apps.core.account.reports.charges import (
    API_KEY_PREFIX,
    locator_id,
    resolve_api_keys,
)
from smarter.lib.django.models.timestamped_model import TimestampedModel
from smarter.lib.manifest.record_locator import models_by_record_locator_prefix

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

NAME_FIELDS = ("name", "display_name", "company_name", "username")
"""The fields that name a row of a model that isn't in :data:`RESOURCE_MODELS`, the first that the model has."""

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


@functools.cache
def locator_models() -> dict[str, tuple[type[Model], str]]:
    """
    The model, and the field that names its rows, of each kind of record locator.

    The kinds of :data:`RESOURCE_MODELS`, then every other model whose rows have hashed record locators, named by the
    first of :data:`NAME_FIELDS` that it has, or by none. Computed once.

    :returns: Each locator prefix's model and name field, which is empty for a model without one.
    """
    retval: dict[str, tuple[type[Model], str]] = {}
    for prefix, model_class in models_by_record_locator_prefix().items():
        if not issubclass(model_class, TimestampedModel):
            continue
        field_names = {field.name for field in model_class._meta.get_fields()}
        name_field = ""
        for candidate in NAME_FIELDS:
            if candidate in field_names:
                name_field = candidate
                break
        retval[prefix] = (model_class, name_field)
    for kind, (app_label, model_name, name_field) in RESOURCE_MODELS.items():
        retval[kind] = (apps.get_model(app_label, model_name), name_field)
    return retval


def resource_names(models: dict[str, tuple[type[Model], str]], ids: dict[str, list[int]]) -> dict[tuple[str, int], str]:
    """
    The names of the resources that exist, in one query per kind.

    :param models: Each kind's model and name field, from :func:`locator_models`.
    :param ids: Each kind's ids.
    :returns: Each existing resource's name, by its kind and id; empty for a model without a name field.
    """
    retval: dict[tuple[str, int], str] = {}
    for kind, kind_ids in ids.items():
        model_class, name_field = models[kind]
        rows = model_class._default_manager.filter(id__in=kind_ids)
        if not name_field:
            for resource_id in rows.values_list("id", flat=True):
                retval[(kind, resource_id)] = ""
            continue
        for row in rows.values("id", name_field):
            retval[(kind, row["id"])] = row[name_field] or ""
    return retval


def resolve_resources(record_locators: Iterable[Optional[str]]) -> dict[str, ResolvedResource]:
    """
    The kind, id and name of the resources that some record locators name, in one query per kind.

    :param record_locators: The locators; None and empty ones are skipped.
    :returns: Each locator's resource. A deleted resource has a null id and an empty name; a kind that has no model
        has neither. A Smarter API key has its name, and a null id: its locator holds its key id.
    """
    models = locator_models()
    ids: dict[str, list[int]] = {}
    found_ids: dict[str, Optional[int]] = {}
    api_key_locators: list[str] = []
    for record_locator in record_locators:
        if not record_locator or record_locator in found_ids:
            continue
        kind = kind_of(record_locator)
        found_ids[record_locator] = None
        if kind == API_KEY_PREFIX:
            api_key_locators.append(record_locator)
            continue
        if kind not in models:
            continue
        model_class, _ = models[kind]
        resource_id = locator_id(model_class, record_locator)
        found_ids[record_locator] = resource_id
        if resource_id is not None:
            ids.setdefault(kind, []).append(resource_id)
    names = resource_names(models, ids)
    api_keys = resolve_api_keys(api_key_locators)
    retval: dict[str, ResolvedResource] = {}
    for record_locator, resource_id in found_ids.items():
        kind = kind_of(record_locator)
        if kind == API_KEY_PREFIX:
            retval[record_locator] = ResolvedResource(kind=kind, resource_id=None, name=api_keys[record_locator].name)
            continue
        if resource_id is None or (kind, resource_id) not in names:
            retval[record_locator] = ResolvedResource(kind=kind, resource_id=None, name="")
            continue
        retval[record_locator] = ResolvedResource(kind=kind, resource_id=resource_id, name=names[(kind, resource_id)])
    return retval


__all__ = [
    "NAME_FIELDS",
    "RESOURCE_MODELS",
    "TOOL_KINDS",
    "ResolvedResource",
    "kind_of",
    "locator_models",
    "resource_names",
    "resolve_resources",
]
