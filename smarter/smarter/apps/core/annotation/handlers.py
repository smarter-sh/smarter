"""
Annotation handlers: the functions with which an integration reacts when its annotations change.

An annotation connects a Smarter resource to a record in another system, such as a customer in a CRM system. When a user
changes that connection, the other system usually has something to do. An integration registers a handler for the domain
name with which its keys begin, e.g. ``acme.com``, and Smarter calls it for each change to an annotation of that domain
or one of its subdomains. A handler is the counterpart of a Kubernetes controller that watches an annotation.

**What it provides**

- :func:`annotation_handler`, the decorator that registers a function, and :class:`AnnotationEvent`, which the function
  receives. An integration needs only these two.
- :func:`register_annotation_handler` and :func:`unregister_annotation_handler`, for registering without a decorator.
- :func:`dispatch_annotation_changes`, which :class:`~smarter.apps.core.annotation.models.AnnotationQuerySet` calls with
  the changes to a resource.

**How it works**

For example, Acme writes a Django app that links LLMClients to the customers in its CRM system:

.. code-block:: python

    # acme_integration/apps.py
    from django.apps import AppConfig

    class AcmeIntegrationConfig(AppConfig):
        name = "acme_integration"

        def ready(self):
            from . import handlers  # noqa: F401  registers the handlers below

    # acme_integration/handlers.py
    from smarter.apps.core.annotation.handlers import AnnotationEvent, annotation_handler
    from .tasks import link_crm_account

    @annotation_handler("acme.com")
    def crm_account(event: AnnotationEvent) -> None:
        if event.change.key == "acme.com/crm-account-id" and event.change.action != "removed":
            link_crm_account.delay(event.model_label, event.object_id, event.change.new_value)

A user then adds ``acme.com/crm-account-id: A-10042`` to an LLMClient's manifest, and applies it. Smarter saves the
annotation, and once the transaction commits, calls ``crm_account()`` with the resource and the change. A change that is
rolled back is never reported.

**Rules**

- A handler is called once for each changed annotation, after the ``annotations_changed`` signal is sent.
- Handlers run in the request that changed the resource, so slow work, such as a call to another system, belongs in a
  Celery task.
- An exception in a handler is logged. It affects neither the resource nor the other handlers.
- Only Smarter's own code can handle ``smarter.sh`` and its subdomains.
- Changes that are made to the rows directly, for example in the Django admin, are not reported.
"""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Optional, Union

from django.db import models, transaction

from smarter.lib import logging

from .contract import AnnotationChange
from .signals import annotations_changed
from .validation import (
    DNS_SUBDOMAIN_PATTERN,
    SmarterAnnotationError,
    is_reserved_annotation_key,
    prefix_matches,
    split_annotation_key,
)

logger = logging.getSmarterLogger(__name__)


@dataclass(frozen=True)
class AnnotationEvent:
    """
    The news that one annotation of one resource changed, as an annotation handler receives it.

    For example, a user applies a manifest that adds ``acme.com/crm-account-id: A-10042`` to an LLMClient. The handler
    that is registered for ``acme.com`` receives an event that identifies the LLMClient, and says that the annotation
    was added and what its value is. Applying a manifest that changes three annotations produces three events.

    Smarter creates the events after the transaction commits, so the handler can rely on the change. ``change`` says
    what happened to the annotation, and the other attributes identify the resource.

    A resource's annotations are also removed when the resource is deleted. ``resource_deleted`` distinguishes that case
    from a user who removed the annotation from a resource that still exists. The deleted resource can no longer be read
    from the database, so pass ``model_label`` and ``object_id`` to a Celery task, not ``instance``.
    """

    instance: models.Model
    """
    The resource.

    After a deletion, it is the deleted instance, and its ``pk`` may be ``None``.
    """

    model_label: str
    """The resource's model, e.g. ``llmclient.LLMClient``."""

    object_id: Union[int, str]
    """
    The resource's primary key.

    Unlike ``instance.pk``, it survives the resource's deletion.
    """

    change: AnnotationChange
    """The annotation's key, and its value before and after."""

    resource_deleted: bool = False
    """True when the annotation was removed because the resource was deleted."""


AnnotationHandler = Callable[[AnnotationEvent], None]
"""A function that receives an :class:`AnnotationEvent` for each changed annotation.

Its return value is ignored.
"""

_handlers: dict[str, list[AnnotationHandler]] = {}
"""The registered handlers, by the prefix they were registered for."""


def register_annotation_handler(prefix: str, handler: AnnotationHandler) -> AnnotationHandler:
    """
    Register a function to be called whenever an annotation of a domain, or one of its subdomains, changes.

    ``smarter.sh`` and its subdomains belong to the Smarter Project, so only Smarter's own code can handle them.
    Registering the same function for the same prefix again has no effect.

    :param prefix: A DNS domain that the integration owns, e.g. ``acme.com``.
    :param handler: The function to call, with an :class:`AnnotationEvent`.
    :returns: The handler, so that the function can be used as a decorator.
    :raises SmarterAnnotationError: If the prefix isn't a DNS subdomain, or is reserved.
    """
    if not DNS_SUBDOMAIN_PATTERN.fullmatch(prefix):
        raise SmarterAnnotationError(f"Annotation handler prefix {prefix!r} must be a lowercase DNS subdomain.")
    module = getattr(handler, "__module__", "")
    if not module:
        module = ""
    if is_reserved_annotation_key(prefix + "/x") and not module.startswith("smarter."):
        raise SmarterAnnotationError(
            f"Annotation prefix {prefix!r} is reserved for the Smarter Project. Use a domain that you own."
        )
    handlers = _handlers.setdefault(prefix, [])
    if handler not in handlers:
        handlers.append(handler)
    logger.debug("%s handles %s", handler, prefix)
    return handler


def annotation_handler(prefix: str) -> Callable[[AnnotationHandler], AnnotationHandler]:
    """
    Register the decorated function as an annotation handler for ``prefix``.

    See :func:`register_annotation_handler`.

    :param prefix: A DNS domain that the integration owns, e.g. ``acme.com``.
    :returns: The decorator.
    """
    return partial(register_annotation_handler, prefix)


def unregister_annotation_handler(prefix: str, handler: AnnotationHandler) -> None:
    """
    Stop calling ``handler`` for ``prefix``.

    Does nothing if it isn't registered.

    :param prefix: The prefix it was registered for.
    :param handler: The handler.
    """
    handlers = _handlers.get(prefix, [])
    if handler in handlers:
        handlers.remove(handler)
    if not handlers:
        _handlers.pop(prefix, None)


def handlers_for_key(key: str) -> list[AnnotationHandler]:
    """
    Return the handlers to call when the annotation ``key`` changes.

    :param key: An annotation key.
    :returns: The handlers of every registered prefix that the key's prefix matches.
    """
    key_prefix, _name = split_annotation_key(key)
    retval: list[AnnotationHandler] = []
    for prefix, handlers in _handlers.items():
        if prefix_matches(key_prefix, prefix):
            retval.extend(handlers)
    return retval


def _send(
    instance: models.Model, object_id: Union[int, str], changes: list[AnnotationChange], resource_deleted: bool
) -> None:
    """
    Send the ``annotations_changed`` signal, and then call the matching handlers for each change.

    An exception in a receiver or a handler is logged, and doesn't stop the others.

    :param instance: The resource.
    :param object_id: The resource's primary key.
    :param changes: The changes to the resource's annotations.
    :param resource_deleted: True if the resource was deleted.
    """
    # pylint: disable=W0212
    model_label = instance._meta.label  # pylint: disable=W0212
    responses = annotations_changed.send_robust(
        sender=instance.__class__,
        instance=instance,
        object_id=object_id,
        changes=changes,
        resource_deleted=resource_deleted,
    )
    for receiver, response in responses:
        if isinstance(response, Exception):
            logger.error(
                "annotations_changed receiver %s failed for %s %s: %s",
                receiver,
                model_label,
                object_id,
                response,
            )
    for change in changes:
        for handler in handlers_for_key(change.key):
            event = AnnotationEvent(
                instance=instance,
                model_label=model_label,
                object_id=object_id,
                change=change,
                resource_deleted=resource_deleted,
            )
            try:
                handler(event)
            # pylint: disable=broad-exception-caught
            except Exception:
                logger.exception(
                    "annotation handler %s failed for %s %s, key %s",
                    handler,
                    model_label,
                    object_id,
                    change.key,
                )


def dispatch_annotation_changes(
    instance: models.Model, changes: list[AnnotationChange], resource_deleted: bool = False
) -> None:
    """
    Report the changes to a resource's annotations, once the transaction commits.

    They go to the receivers of the ``annotations_changed`` signal, and then to the matching handlers. Outside a
    transaction, they are reported immediately. If there are no changes, or the resource has no primary key,
    the function does nothing.

    :param instance: The resource.
    :param changes: The changes to the resource's annotations.
    :param resource_deleted: True if the resource was deleted.
    """
    if not changes:
        return
    object_id: Optional[Union[int, str]] = instance.pk
    if object_id is None:
        return
    transaction.on_commit(partial(_send, instance, object_id, list(changes), resource_deleted))


__all__ = [
    "AnnotationEvent",
    "AnnotationHandler",
    "annotation_handler",
    "dispatch_annotation_changes",
    "handlers_for_key",
    "register_annotation_handler",
    "unregister_annotation_handler",
]
