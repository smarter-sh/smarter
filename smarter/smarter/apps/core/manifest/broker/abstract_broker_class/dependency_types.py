"""
How one resource's dependence on another is represented, and the helpers with which a broker states it.

Smarter refuses to delete a resource that another one uses. Each kind's broker therefore states which resources use its
own, with the types and functions of this module. Import them from :mod:`smarter.apps.core.manifest.broker`.

**What it provides**

- :data:`SAMDependency` is a dependent resource: its broker, or a :class:`SAMDependencyReference`, which has only its
  kind, name and owner.
- :data:`SAMDependents` is what a broker's ``dependents()`` returns: the rows that refer to a resource, by kind.
- :func:`rows_with_pk` and :func:`rows_that_find` help to write ``dependents()`` and ``references()``, the first for a
  foreign key, and the second for a reference by name.
- :func:`dependents_exist` checks whether there is a first row, and leaves the others unread.
- :func:`memoized_dependencies` decorates a broker's ``dependencies()``, so that its queries run once per broker.

:class:`~smarter.apps.core.manifest.broker.abstract_broker_class.dependencies.BrokerDependencies` is the layer of the
broker that uses them.
"""

from functools import wraps
from typing import (
    TYPE_CHECKING,
    Callable,
    Iterable,
    Iterator,
    List,
    Optional,
    Tuple,
    TypeVar,
    Union,
)

from django.db import models

from smarter.apps.core.account.models import (
    Account,
    UserProfile,
)

if TYPE_CHECKING:
    from .broker import AbstractBroker


def memoized_dependencies(func: Callable[..., List["SAMDependency"]]) -> Callable[..., List["SAMDependency"]]:
    """
    Memoize a broker's :meth:`AbstractBroker.dependencies` for the lifetime of the broker.

    Finding the dependencies takes queries, and building a broker for each takes more, so the decorated method runs at
    most once per broker. :meth:`AbstractBroker.dependency_references`, which the check before a deletion uses, bypasses
    the memoized value and always reads the current dependencies.

    .. code-block:: python

        class SAMGuardrailBroker(AbstractBroker[Guardrail, Guardrail]):

            @memoized_dependencies
            def dependencies(self) -> List[SAMDependency]:
                return self.dependency_brokers_for(self.guardrail)

    :param func: The broker's ``dependencies()`` method.
    :returns: The memoized method.
    """

    # pylint: disable=W0212
    @wraps(func)
    def wrapper(self: "AbstractBroker") -> List["SAMDependency"]:
        """
        Return the broker's dependencies, which are computed on the first call.

        :returns: The dependencies.
        """
        if self._dependencies is None:
            self._dependencies = func(self)
        return self._dependencies

    return wrapper


class SAMDependencyReference:
    """
    A resource that depends on another, identified by its kind, name and owner, without a broker.

    It takes the place of a broker in a list of dependencies in two cases:

    - :meth:`AbstractBroker.dependency_references` returns one for each dependent resource, because its callers need
      only the kind, name and owner, and building a broker is much slower.
    - :meth:`AbstractBroker.dependency_broker` returns one when the dependent resource's broker cannot be created, for
      example for a plugin whose stored model has since been removed from the list of valid models.

    In the second case the reference keeps the dependency visible. Smarter still refuses to delete the resource that is
    in use, and ``describe`` still lists the dependent resource in ``status.dependencies``.

    .. code-block:: python

        dependency = SAMDependencyReference(kind="StaticPlugin", name="everlasting_gobstopper", user_profile=user_profile)
        print(dependency.kind, dependency.name, dependency.account)

    :param kind: The SAM kind of the resource, e.g. ``SAMKinds.STATIC_PLUGIN_V2.value``.
    :param name: The resource's manifest name.
    :param user_profile: The resource's owner.
    """

    def __init__(self, kind: str, name: str, user_profile: Optional[UserProfile]):
        self.kind = kind
        self.name = name
        self.user_profile = user_profile

    @property
    def account(self) -> Optional[Account]:
        """The account of the resource's owner, or None if the resource has no owner."""
        return self.user_profile.account if self.user_profile else None

    def __repr__(self) -> str:
        """
        Return a representation for debugging, with the kind, name and owner of the resource.

        :returns: The representation.
        """
        return f"{self.__class__.__name__}(kind={self.kind}, name={self.name}, user_profile={self.user_profile})"


SAMDependency = Union["AbstractBroker", SAMDependencyReference]
"""A resource that depends on another: its broker, or a reference to it when its broker fails to initialize."""


SAMDependents = List[Tuple[Optional[str], Iterable[models.Model]]]
"""
The resources that depend on another, as their Django ORM rows, grouped by SAM kind.

Each pair is a kind, e.g. ``SAMKinds.LLM_CLIENT.value``, and the rows of that kind, usually a
lazy QuerySet. A kind of None means that each row has its own kind, in its ``kind`` field, as a
plugin's PluginMeta does. See :meth:`AbstractBroker.dependents`.
"""


def dependents_exist(rows: Iterable[models.Model]) -> bool:
    """
    Return whether there is at least one row, reading as few rows as possible.

    A QuerySet is checked with one ``EXISTS`` query. Any other iterable is read up to its first item, so a generator
    that filters rows in Python stops at the first match.

    :param rows: The rows of one kind, from :meth:`AbstractBroker.dependents`.
    :returns: True if there is a row.
    """
    if isinstance(rows, models.QuerySet):
        return rows.exists()
    return next(iter(rows), None) is not None


RowT = TypeVar("RowT", bound=models.Model)
"""A Django ORM model, as :func:`rows_with_pk` returns rows of."""


def rows_with_pk(manager: "models.Manager[RowT]", pk: Optional[int]) -> "models.QuerySet[RowT]":
    """
    Return the row that has a primary key, as a QuerySet.

    A broker's :meth:`AbstractBroker.references` uses it for a nullable foreign key, e.g. ``rows_with_pk(Secret.objects,
    llmhost.api_key_secret_id)``. Unlike a filter on the reverse relation, it also works for an unsaved instance.

    :param manager: The model's manager, e.g. ``Secret.objects``.
    :param pk: The primary key, e.g. a foreign key's id, or None.
    :returns: A QuerySet with the row, or an empty QuerySet if the key is None or there is no such row.
    """
    if pk is None:
        return manager.none()
    rows = manager.filter(pk=pk)
    return rows


def rows_that_find(
    rows: Iterable[RowT], instance: models.Model, find: Callable[[RowT], Optional[models.Model]]
) -> Iterator[RowT]:
    """
    Yield the rows whose reference by name resolves to a particular resource.

    Some manifests refer to a resource by name, without a foreign key. For example, a Catalog names the plugin that it
    is loaded from. Several accounts may have a resource of that name, so a row depends on this one only if the name
    resolves to it for the row's own owner. A broker's :meth:`AbstractBroker.dependents` uses this function for such
    references, with the same lookup that Smarter uses when it reads the resource.

    :param rows: The rows that contain the resource's name.
    :param instance: The resource, e.g. a Secret.
    :param find: A function that returns the resource to which a row's reference resolves, or None.
    :returns: An iterator over the rows that resolve to ``instance``.
    """
    for row in rows:
        found = find(row)
        if found is not None and found == instance:
            yield row
