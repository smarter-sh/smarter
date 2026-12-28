"""
The registry of brokers: finds the class that handles a kind of manifest.

When a user runs ``smarter apply -f guardrail.yaml``, the platform reads ``kind: Guardrail``, and needs the code that
knows what to do with a Guardrail. That code is the kind's broker, a subclass of
:class:`~smarter.apps.core.manifest.broker.AbstractBroker`. The brokers are spread over many apps. Some of the code that
needs them, such as the Django admin in the account app, is imported by all those apps, so it can't import the brokers
itself. The registry connects the two: each app says which broker it has, and anyone can ask for one by its kind.

**What it provides**

- :func:`get_broker` returns the broker class of a kind. Most callers need only this.
- :func:`get_model` returns the Django model of a kind.
- :func:`broker_classes` returns all of them, for example to find everything that a user owns.
- :func:`register_brokers` adds an app's brokers.
- :func:`registered_kinds` and :func:`unregistered_kinds` tell which kinds have a broker, and which don't.

**How it works**

1. The Guardrail app names its broker in its configuration, as a dotted path:

   .. code-block:: python

       class GuardrailConfig(SmarterAppConfig):
           sam_brokers = {
               SAMKinds.GUARDRAIL.value: (
                   "smarter.apps.backoffice.guardrail.manifest.brokers.guardrail.SAMGuardrailBroker"
               ),
           }

2. When Django starts, :meth:`SmarterAppConfig.ready() <smarter.apps.core.platform.app_config.SmarterAppConfig.ready>`
   passes it to :func:`register_brokers`. Only the path is stored, so nothing is imported yet.
3. The first time that any broker is needed, :func:`broker_classes` imports all of them, and keeps the classes.

**Rules**

- The registry is complete once Django's apps are ready. Code that runs earlier must not use it.
- A kind has exactly one broker. A second one, or an unknown kind, stops the start of the platform with a
  :class:`~smarter.common.exceptions.SmarterConfigurationError`.
- A disabled app registers its brokers too. Whether a kind is enabled is for
  :func:`~smarter.apps.core.platform.sam.apps.kind_is_enabled` to say.

A kind that no app registered a broker for is reported by :mod:`smarter.apps.core.platform.sam.checks`.
"""

import functools
from collections.abc import Mapping
from typing import TYPE_CHECKING, Optional

from django.db import models
from django.utils.module_loading import import_string
from smarter_types import SAMKinds

from smarter.common.exceptions import SmarterConfigurationError, SmarterValueError

if TYPE_CHECKING:
    from smarter.apps.core.manifest.broker import AbstractBroker

_broker_paths: dict[str, str] = {}
"""The dotted path of each kind's broker class, by kind, as the apps registered them."""


def register_brokers(brokers: Mapping[str, str]) -> None:
    """
    Register the broker of each of an app's kinds.

    :param brokers: The dotted path of each kind's broker class, by kind, e.g. ``{"Guardrail": "smarter.apps...."}``.
    :raises SmarterConfigurationError: If a kind is unknown, or already has another broker.
    """
    known_kinds = SAMKinds.all()
    for kind, path in brokers.items():
        if kind not in known_kinds:
            raise SmarterConfigurationError(f"{path} is registered for {kind}, which is not a SAM kind.")
        registered_path = _broker_paths.get(kind)
        if registered_path is not None and registered_path != path:
            raise SmarterConfigurationError(f"{kind} has two brokers: {registered_path} and {path}.")
        _broker_paths[kind] = path
    # a new kind invalidates the classes that were imported so far.
    broker_classes.cache_clear()
    lower_case_brokers.cache_clear()


def registered_kinds() -> list[str]:
    """
    Return the kinds that have a registered broker, in the order of :meth:`smarter_types.SAMKinds.all`.

    :returns: The kinds.
    """
    retval = []
    for kind in SAMKinds.all():
        if kind in _broker_paths:
            retval.append(kind)
    return retval


@functools.cache
def broker_classes() -> dict[str, type["AbstractBroker"]]:
    """
    Return each registered kind's broker class, importing the brokers' modules the first time.

    The result is kept until another app registers its brokers. Callers share it, so they must not change it.

    :returns: The broker classes, by kind, in the order of :meth:`smarter_types.SAMKinds.all`.
    """
    retval: dict[str, type["AbstractBroker"]] = {}
    for kind in registered_kinds():
        path = _broker_paths[kind]
        retval[kind] = import_string(path)
    return retval


@functools.cache
def lower_case_brokers() -> dict[str, type["AbstractBroker"]]:
    """
    Return the broker classes keyed by each kind in lower case, for :func:`get_broker`'s case-insensitive lookup.

    :returns: The broker classes, by kind in lower case.
    """
    retval: dict[str, type["AbstractBroker"]] = {}
    for kind, broker_class in broker_classes().items():
        retval[kind.lower()] = broker_class
    return retval


def get_broker(kind: str) -> Optional[type["AbstractBroker"]]:
    """
    Return the broker class of a kind, whatever its case, e.g. ``Guardrail`` or ``guardrail``.

    :param kind: The kind.
    :returns: The broker class, or None if no broker is registered for the kind.
    """
    lower_kind = kind.lower()
    retval = lower_case_brokers().get(lower_kind)
    return retval


def get_model(kind: str) -> type[models.Model]:
    """
    Return the Django model that holds the name and owner of a kind's resources, e.g. ``PluginMeta`` for ``SqlPlugin``.

    The kind's broker declares the model, so a core app can query the resources of an app that it can't import.

    :param kind: The kind, e.g. ``Provider``.
    :returns: The model.
    :raises SmarterValueError: If no broker is registered for the kind.
    """
    broker_class = get_broker(kind)
    if broker_class is None:
        raise SmarterValueError(f"No broker is registered for the kind {kind}.")
    retval = broker_class.ORMMetaModelClass
    return retval


def unregistered_kinds() -> list[str]:
    """
    Return the SAM kinds that no app registered a broker for.

    :returns: The kinds, in the order of :meth:`smarter_types.SAMKinds.all`. Empty when every kind has its broker.
    """
    retval = []
    for kind in SAMKinds.all():
        if kind not in _broker_paths:
            retval.append(kind)
    return retval


__all__ = [
    "broker_classes",
    "get_broker",
    "get_model",
    "register_brokers",
    "registered_kinds",
    "unregistered_kinds",
]
