"""
Record locators, which identify a single object of any Smarter resource.

A record locator consists of the lowercase name of the Django model, a hyphen, and the hashed id of the object, e.g.
``llmclient-rMTAwMDAxMwx``. Manifests contain it as ``status.recordLocator``.

See also :attr:`smarter.lib.django.models.timestamped_model.TimestampedModel.record_locator`, and
:mod:`smarter.apps.backoffice.console.console_pages`, which determines the web console's pages for a record locator.
"""

import functools

from django.apps import apps
from django.db import models


def record_locator_prefix(model_class: type) -> str:
    """
    Return the prefix of a model's record locators.

    :param model_class: The Django model, e.g. :class:`smarter.apps.frontoffice.llmclient.models.LLMClient`.
    :returns: The lowercase name of the class, e.g. ``llmclient``.
    """
    return model_class.__name__.lower()


@functools.cache
def models_by_record_locator_prefix() -> dict[str, type[models.Model]]:
    """
    Return the Django models that have record locators.

    These are the models with a ``get_object_by_locator()`` method, which
    :class:`~smarter.lib.django.models.timestamped_model.TimestampedModel` defines. The result is cached for the
    lifetime of the process, and must not be modified.

    :returns: The models, keyed by the prefix of their record locators.
    """
    retval: dict[str, type[models.Model]] = {}
    for model in apps.get_models():
        get_object_by_locator = getattr(model, "get_object_by_locator", None)
        if callable(get_object_by_locator):
            retval[record_locator_prefix(model)] = model
    return retval


def parse_record_locator(record_locator: str) -> tuple[str, str]:
    """
    Split a record locator into its prefix and identifier.

    .. code-block:: python

        parse_record_locator("llmclient-rMTAwMDAxMwx")
        # ('llmclient', 'rMTAwMDAxMwx')

    The record locator is split at the first hyphen, because an identifier such as the ``key_id`` of an API key can
    contain hyphens.

    :param record_locator: The record locator.
    :returns: A tuple of the prefix and the identifier.
    :raises ValueError: If either part is missing.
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
