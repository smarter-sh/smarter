"""
Ownership: which Django models hold the resources that a person can own.

When an employee leaves, someone wants to delete their user. Deleting it would also delete everything that the person
built: LLMClients that customers use, Secrets that other resources need. Smarter therefore refuses to delete a user who
still owns something, and lists what they own. To do so, it must search the resources of every kind, and
:func:`owned_models` returns the models to search.

**How it works**

For example, an administrator runs ``smarter delete user`` for Maria:

1. :meth:`~smarter.apps.core.identity.manifest.brokers.user.dependencies.UserBrokerDependencies.dependents` filters each
   of the models by their owner. It finds an LLMClient and two Secrets.
2. The User broker refuses to delete Maria, and names the three resources.
3. Once none of them belongs to Maria any more, the administrator runs the command again, and it succeeds.

**Rules**

- The list comes from the registry of brokers, :mod:`smarter.apps.core.platform.sam.registry`, and isn't maintained by
  hand. A new kind is included as soon as its app registers a broker, and this module imports none of the apps.
- The model of a kind is its broker's :attr:`~smarter.apps.core.manifest.broker.AbstractBroker.ORMMetaModelClass`, which
  holds a resource's name and owner.
- The kinds in :data:`NOT_OWNED_RESOURCES` are left out. A person's prompts have an owner too, but they are a record of
  the person's work, not something that others depend on.
"""

import functools
from typing import Optional

from smarter.apps.core.account.models import MetaDataWithOwnershipModel
from smarter.apps.core.platform.sam.kinds import SAMKinds, current_kind
from smarter.apps.core.platform.sam.registry import broker_classes

NOT_OWNED_RESOURCES: tuple[str, ...] = (SAMKinds.PROMPT.value,)
"""
The kinds whose rows have an owner, but never prevent the deletion of their owner.

A Prompt is a user's chat session with an LLMClient, and is deleted together with the user. See :func:`owned_models`.
"""


@functools.cache
def owned_models() -> tuple[tuple[Optional[str], type[MetaDataWithOwnershipModel]], ...]:
    """
    Return the models of every kind of resource that a user can own.

    The result contains the subclasses of :class:`~smarter.apps.core.account.models.MetaDataWithOwnershipModel`, except
    those of the kinds in :data:`NOT_OWNED_RESOURCES`. Deprecated kinds are left out, because the kinds that replace them
    have the same models. A model that several kinds share, such as the plugins'
    ``PluginMeta``, appears once, without a kind, because each of its rows names its own.

    The registry is complete once Django's apps are ready, so the result is computed once per process. It is a tuple, so
    that no caller can change the cached value.

    :returns: (kind, model) pairs, in the order of :meth:`smarter_types.SAMKinds.all`. The kind is None for a shared
        model.
    """
    kinds_of_model: dict[type[MetaDataWithOwnershipModel], list[str]] = {}
    for kind, broker_class in broker_classes().items():
        if kind in NOT_OWNED_RESOURCES:
            continue
        # a deprecated kind shares its model with the kind that replaces it, which names the model's rows.
        if current_kind(kind) != kind:
            continue
        model = broker_class.ORMMetaModelClass
        if not issubclass(model, MetaDataWithOwnershipModel):
            continue
        kinds = kinds_of_model.setdefault(model, [])
        kinds.append(kind)
    retval: list[tuple[Optional[str], type[MetaDataWithOwnershipModel]]] = []
    for model, kinds in kinds_of_model.items():
        model_kind: Optional[str] = None
        if len(kinds) == 1:
            model_kind = kinds[0]
        retval.append((model_kind, model))
    return tuple(retval)


__all__ = ["NOT_OWNED_RESOURCES", "owned_models"]
