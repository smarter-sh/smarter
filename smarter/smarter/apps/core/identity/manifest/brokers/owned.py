"""
The models of every kind of resource that a user owns, read from the registry of SAM brokers.

See :mod:`smarter.apps.core.platform.sam.registry`. A kind's model is its broker's
:attr:`~smarter.apps.core.manifest.broker.AbstractBroker.ORMMetaModelClass`, the model that holds a resource's name and
owner.
"""

import functools
from typing import Optional

from smarter.apps.core.account.models import MetaDataWithOwnershipModel
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.core.platform.sam.registry import broker_classes

NOT_OWNED_RESOURCES: tuple[str, ...] = (SAMKinds.PROMPT.value,)
"""
The kinds whose rows have an owner, but aren't resources that the owner manages.

A Prompt is a user's chat session with an LLMClient, which is deleted with its user, so it never keeps a user from
being deleted. See :func:`owned_models`.
"""


@functools.cache
def owned_models() -> tuple[tuple[Optional[str], type[MetaDataWithOwnershipModel]], ...]:
    """
    Return the models of every kind of resource that a user owns.

    Only models that a user owns, the subclasses of :class:`~smarter.apps.core.account.models.MetaDataWithOwnershipModel`,
    are listed, less the kinds of :data:`NOT_OWNED_RESOURCES`. A model that several kinds share, a plugin's
    ``PluginMeta``, is listed once, with no kind, since each of its rows names its own. A kind whose app registers its
    broker is therefore listed without any other change.

    The registry is complete once Django's apps are ready, so the result is computed once per process, and is a
    tuple, so that no caller can change it.

    :returns: (kind, model) pairs, in the order of :meth:`smarter_types.SAMKinds.all`. The kind is None for a shared
        model.
    """
    kinds_of_model: dict[type[MetaDataWithOwnershipModel], list[str]] = {}
    for kind, broker_class in broker_classes().items():
        if kind in NOT_OWNED_RESOURCES:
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
