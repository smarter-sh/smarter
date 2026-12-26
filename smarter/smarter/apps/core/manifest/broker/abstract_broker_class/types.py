"""
The type variables, type aliases and constants that the layers of the abstract broker share.

A broker is generic in two Django ORM models: the model of its resource, :data:`ModelT`, and the model that holds the
resource's name and owner, :data:`MetaModelT`. A kind's broker states both, as in ``AbstractBroker[Secret, Secret]``,
and a type checker then knows that its ``orm_instance`` is a ``Secret``. Each layer is generic in the same two models.

- :data:`OwnedModelT` is the model of a row that is looked up by its name and owner, in
  :meth:`~smarter.apps.core.manifest.broker.abstract_broker_class.orm.BrokerOrm.get_owned_object`.
- :data:`SmarterRequest` is any of the request classes that a broker's command may receive.
- :data:`KNOWN_KINDS` is the set of kinds that a broker accepts, and :data:`SUPPORTED_API_VERSIONS` the versions of the
  manifest's format.
"""

from typing import (
    TypeVar,
    Union,
)

from django.core.handlers.asgi import ASGIRequest
from django.db import models
from django.http import HttpRequest
from rest_framework.request import Request

from smarter.apps.core.journal.enum import (
    SmarterJournalThings,
)
from smarter.apps.core.platform.models import MetaDataModel
from smarter.common.api import SmarterApiVersions

SUPPORTED_API_VERSIONS = [SmarterApiVersions.V1]
SmarterRequest = Union[HttpRequest, Request, ASGIRequest]
OwnedModelT = TypeVar("OwnedModelT", bound=MetaDataModel)
"""A Django ORM model that has a name and an owner, as :meth:`AbstractBroker.get_owned_object` looks up.

E.g. a ``MetaDataWithOwnershipModel``, or a ``Budget``.
"""
ModelT = TypeVar("ModelT", bound=models.Model)
"""The Django ORM model of a broker's resource, its :attr:`AbstractBroker.ORMModelClass`."""
MetaModelT = TypeVar("MetaModelT", bound=models.Model)
"""The Django ORM model that holds a broker's resource's name and owner, its :attr:`AbstractBroker.ORMMetaModelClass`.

For most kinds it is the same model as :data:`ModelT`. A plugin's is its ``PluginMeta``.
"""
KNOWN_KINDS: frozenset[str] = frozenset(SmarterJournalThings.all())
"""Every valid broker kind.

An enum's members are fixed, so the set is built once.
"""
