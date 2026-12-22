"""
Record locators: the identifier of one row of a Smarter resource.

A record locator identifies one row of a Smarter resource, e.g. ``llmclient-rMTAwMDAxMwx``: the
lower-cased name of its Django model class, a hyphen, and the row's hashed id. A manifest returns it
as ``status.recordLocator``. See
:attr:`smarter.lib.django.models.timestamped_model.TimestampedModel.record_locator`.

The web console's pages of a resource are built from its record locator by
:mod:`smarter.apps.backoffice.dashboard.console_pages`.
"""

import functools

from django.apps import apps
from django.db import models


def record_locator_prefix(model_class: type) -> str:
    """
    The prefix of a model's record locators: the lower-cased name of its class, e.g. ``llmclient``.

    :param model_class: The Django model class, e.g. :class:`smarter.apps.frontoffice.llmclient.models.LLMClient`.
    :returns: The prefix, without the hyphen.
    """
    return model_class.__name__.lower()


@functools.cache
def models_by_record_locator_prefix() -> dict[str, type[models.Model]]:
    """
    Return each Django model that has record locators, by the prefix of its record locators.

    A model has record locators when it has ``get_object_by_locator()``, as every
    :class:`~smarter.lib.django.models.timestamped_model.TimestampedModel` has. The installed models don't
    change while the process runs, so the map is computed once per process. Callers must not change it.

    :returns: The models, e.g. ``{"guardrail": Guardrail, ...}``.
    :rtype: dict[str, type[models.Model]]
    """
    retval: dict[str, type[models.Model]] = {}
    for model in apps.get_models():
        get_object_by_locator = getattr(model, "get_object_by_locator", None)
        if callable(get_object_by_locator):
            retval[record_locator_prefix(model)] = model
    return retval


def parse_record_locator(record_locator: str) -> tuple[str, str]:
    """
    Split a record locator into its prefix and the rest, usually a hashed id.

    .. code-block:: python

        parse_record_locator("llmclient-rMTAwMDAxMwx")
        # ('llmclient', 'rMTAwMDAxMwx')

    The prefix is everything before the first hyphen, because a model's class name has none, and
    the rest may have some, e.g. the ``key_id`` of an api key.

    :param record_locator: The record locator.
    :returns: The prefix and the rest.
    :raises ValueError: If the record locator has no prefix, or nothing after it.
    """
    prefix, _, rest = (record_locator or "").partition("-")
    if not prefix or not rest:
        raise ValueError(f"Not a record locator: {record_locator!r}")
    return prefix, rest


__all__ = [
    "models_by_record_locator_prefix",
    "parse_record_locator",
    "record_locator_prefix",
]
