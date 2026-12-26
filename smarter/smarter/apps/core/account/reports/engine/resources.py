"""
Resource names: how a usage report converts record locators into the resources that they identify.

A charge or a journal entry refers to a resource by its record locator, such as ``llmclient-rc2x``, which consists of
the lower-case name of the resource's model and its hashed id. A person who reads a report needs the resource's name
instead. :func:`resolve_resources` converts any number of record locators into a kind, an id and a name, with one query
for each kind:

.. code-block:: python

   resources = resolve_resources(["llmclient-rc2x", "provider-a81f"])
   resources["llmclient-rc2x"].kind  # "llmclient"
   resources["llmclient-rc2x"].name  # the LLMClient's name, or empty if it was deleted

**How it finds the model**

The module looks models up by app label instead of importing them, so it doesn't depend on the apps whose resources it
names. :data:`RESOURCE_MODELS` lists the kinds that reports commonly name. Because a CLI command can act on any kind of
resource, such as a Secret or a Budget, :func:`locator_models` adds every other model that has record locators.

Smarter API keys are the exception, because their record locator contains the ``key_id`` instead of a hashed id.
:func:`~smarter.apps.core.account.reports.charges.resolve_api_keys` finds their names.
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
"""The kinds of resource that a report can name, by record locator prefix: app label, model and name field."""

NAME_FIELDS = ("name", "display_name", "company_name", "username")
"""
The fields that can contain the name of a row whose model isn't in :data:`RESOURCE_MODELS`.

The first one that the model has is used.
"""

TOOL_KINDS = ("pluginmeta", "mcpclient", "extension", "vectorsearch")
"""The kinds of resource that an LLM calls as a tool, whose charges are of type plugin or tool."""


@dataclass
class ResolvedResource:
    """
    The resource that a record locator identifies, as a report displays it.

    :func:`resolve_resources` creates one ``ResolvedResource`` for each record locator, even if the resource no longer
    exists, so a report can always describe past usage.

    - ``kind``: the record locator's prefix, such as ``llmclient``.
    - ``resource_id``: the id of the resource, or None if it was deleted or its kind is unknown. It is always None for a
      Smarter API key.
    - ``name``: the resource's name, or empty if it was deleted, its kind is unknown, or its model has no name field.
    """

    kind: str
    resource_id: Optional[int]
    name: str


def kind_of(record_locator: str) -> str:
    """
    Return the kind of resource that a record locator identifies, which is its prefix.

    :param record_locator: The record locator, such as ``llmclient-rc2x``.
    :returns: The prefix, such as ``llmclient``, or an empty string if the record locator contains no hyphen.
    """
    prefix, separator, _ = record_locator.partition("-")
    if not separator:
        return ""
    return prefix


@functools.cache
def locator_models() -> dict[str, tuple[type[Model], str]]:
    """
    Return the model of each kind of record locator, and the field that contains its rows' names.

    The result contains the kinds of :data:`RESOURCE_MODELS`, and every other model whose rows have hashed record
    locators. For the latter, the name field is the first of :data:`NAME_FIELDS` that the model has. The result is
    cached for the lifetime of the process.

    :returns: The model and its name field, by record locator prefix. The name field is empty for a model that has none.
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
    Return the names of the resources that exist, with one query for each kind.

    :param models: The model and the name field of each kind, from :func:`locator_models`.
    :param ids: The ids of the resources to find, by kind.
    :returns: The name of each resource that exists, by kind and id. It is empty for a model without a name field.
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
    Return the kind, id and name of the resources that record locators identify, with one query for each kind.

    :param record_locators: The record locators. None and empty strings are ignored.
    :returns: The resource for each record locator, including those whose resource does not exist.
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
