"""
The seventh layer of the abstract broker: which resources use this one, and which ones it uses.

An AI application consists of several resources. An LLMClient uses a plugin, the plugin uses a connection, and the
connection uses the Secret that has its password. Deleting that Secret would break the application, which may belong to
somebody else. This layer knows the relations, and prevents it.

**What a kind states**

- ``dependents()``: the rows of the resources that use a given one.
- ``references()``: the opposite, the rows of those that it uses.

**What the layer derives from them**

- ``verify_no_dependencies()`` stops a deletion, with an error that names the resources in the way.
- ``dependencies_status()`` lists them in the ``status`` of ``describe``.
- ``has_dependents()`` answers yes or no with a few queries, for the lists of the web console.
- ``dependency_brokers_for()`` creates the broker of each.

A user learns the names of the resources that they may read, and only the number of the others.

The types and helpers are in :mod:`~smarter.apps.core.manifest.broker.abstract_broker_class.dependency_types`.
"""

from abc import abstractmethod
from typing import (
    Iterable,
    List,
    Optional,
)

import inflect
from django.db import models

from smarter.apps.core.account.models import (
    UserProfile,
)
from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
)
from smarter.apps.core.platform.sam import registry
from smarter.apps.core.platform.sam.names import dependent_name
from smarter.lib import logging
from smarter.lib.manifest.broker.error_classes import (
    SAMBrokerDependenciesError,
    SAMBrokerInternalError,
    SAMBrokerNotImplementedError,
)
from smarter.lib.typing import SmarterDictType

from .dependency_types import (
    SAMDependency,
    SAMDependencyReference,
    SAMDependents,
    dependents_exist,
)
from .permissions import BrokerPermissions
from .types import MetaModelT, ModelT
from .utils import should_log

logger = logging.getSmarterLogger(__name__, condition_func=should_log)

inflect_engine = inflect.engine()


class BrokerDependencies(BrokerPermissions[ModelT, MetaModelT]):
    """
    The relations between the broker's resource and the others, which decide whether it can be deleted.

    It is the seventh layer of :class:`~smarter.apps.core.manifest.broker.abstract_broker_class.AbstractBroker`, and is
    used only as a part of it.

    A subclass for a kind implements :meth:`dependents`, :meth:`references` and :meth:`dependencies`, and calls
    :meth:`verify_no_dependencies` in its ``delete()``, before it deletes anything.
    """

    @abstractmethod
    def dependencies(self) -> List[SAMDependency]:
        """
        Return a broker for each resource that depends on this resource.

        A resource depends on this one if it refers to it, so that deleting this resource would break the other, or
        delete it too. For example, an LLMClient that lists a Guardrail in its ``spec.guardrails`` depends on that
        Guardrail. The dependent resources may belong to other users.

        A subclass usually returns ``self.dependency_brokers_for(<its ORM instance>)``, so that the result agrees with
        :meth:`dependents`, and decorates the method with :func:`memoized_dependencies`.

        .. code-block:: python

            broker = SAMGuardrailBroker(request=request, name="stupid_input", kind="Guardrail")
            for dependency in broker.dependencies():
                print(dependency.kind, dependency.name)
            # LLMClient smarter_example

        :returns: A broker for each dependent resource, or an empty list. A :class:`SAMDependencyReference` replaces a
            broker that cannot be created. See :meth:`dependency_broker`.
        """
        raise SAMBrokerNotImplementedError(message="dependencies() not implemented", thing=self.thing)

    @classmethod
    def dependents(cls, instance: MetaModelT) -> SAMDependents:
        """
        Return the rows of the resources that depend on a resource, without building brokers.

        This is the one place where a broker states which resources refer to its kind of resource. :meth:`dependencies`
        builds a broker for each of these rows. :meth:`has_dependents` only checks whether there are any, which is much
        faster: the resource lists call it for every row that they show, to decide whether the row can be deleted.

        Return lazy QuerySets where possible, so that :meth:`has_dependents` can check each with one ``EXISTS`` query.
        Rows that can only be filtered in Python may be a generator.

        .. code-block:: python

            @classmethod
            def dependents(cls, instance: Guardrail) -> SAMDependents:
                llmclients = LLMClient.objects.filter(
                    id__in=LLMClientGuardrails.objects.filter(guardrail=instance).values("llmclient_id")
                )
                return [(SAMKinds.LLM_CLIENT.value, llmclients)]

        :param instance: The resource's Django ORM instance, e.g. a Guardrail.
        :returns: The kinds and rows of the resources that depend on it, or an empty list.
        :raises SAMBrokerNotImplementedError: If the broker does not implement the method.
        """
        raise SAMBrokerNotImplementedError(message=f"{cls.__name__}.dependents() not implemented")

    @classmethod
    def has_dependents(cls, instance: MetaModelT) -> bool:
        """
        Return whether any resource depends on a resource.

        The method checks the kinds of :meth:`dependents` one at a time, and stops at the first that has a row. It
        builds no brokers, so it costs only a few ``EXISTS`` queries.

        .. code-block:: python

            if SAMGuardrailBroker.has_dependents(guardrail):
                print("an LLMClient or a Proxy uses this guardrail")

        :param instance: The resource's Django ORM instance, e.g. a Guardrail.
        :returns: True if any resource depends on it.
        :raises SAMBrokerNotImplementedError: If the broker does not implement :meth:`dependents`.
        """
        for _, rows in cls.dependents(instance):
            if dependents_exist(rows):
                return True
        return False

    @classmethod
    def references(cls, instance: MetaModelT) -> SAMDependents:
        """
        Return the rows of the resources that a resource uses, the opposite of :meth:`dependents`.

        A resource uses another if it refers to it, by name in its manifest or by a foreign key. For example, an
        LLMClient uses the Guardrails in its ``spec.guardrails``, and an SqlConnection uses the Secret that holds its
        password. Each relation that this method returns is also returned by :meth:`dependents` of the other kind.
        :func:`smarter.apps.backoffice.console.dependency_tree.dependency_tree` follows the relations recursively.

        .. code-block:: python

            @classmethod
            def references(cls, instance: MCPClient) -> SAMDependents:
                secrets = Secret.objects.filter(pk=instance.credentials_id)
                return [(SAMKinds.SECRET.value, secrets)]

        :param instance: The resource's Django ORM instance, e.g. an LLMClient.
        :returns: The kinds and rows of the resources that it uses, or an empty list. A kind of None means that each row
            has a kind of its own, in its ``kind`` field, as a plugin's ``PluginMeta`` does.
        :raises SAMBrokerNotImplementedError: If the broker does not implement the method.
        """
        raise SAMBrokerNotImplementedError(message=f"{cls.__name__}.references() not implemented")

    @property
    def dependency_tree_instance(self) -> Optional[models.Model]:
        """
        The Django ORM row that is the root of the resource's dependency tree, and that :meth:`references` accepts.

        :func:`smarter.apps.backoffice.console.dependency_tree.dependency_tree` builds the tree from it. It is
        :attr:`orm_instance`, unless the other kinds refer to a different row, as they do to a plugin's ``PluginMeta``.

        :returns: The row, or None if the resource does not exist.
        """
        return self.orm_instance

    def dependency_brokers_for(self, instance: Optional[MetaModelT]) -> List[SAMDependency]:
        """
        Return a broker for each resource that depends on a resource, according to :meth:`dependents`.

        :param instance: The resource's Django ORM instance, or None if it does not exist.
        :returns: A broker, or a reference, for each dependent resource, or an empty list if the resource does not
            exist. See :meth:`dependency_brokers`.
        """
        if instance is None:
            return []
        retval: List[SAMDependency] = []
        for kind, rows in self.dependents(instance):
            retval += self.dependency_brokers(kind, rows)
        return retval

    def dependency_broker(
        self,
        kind: str,
        instance: models.Model,
        name: Optional[str] = None,
        user_profile: Optional[UserProfile] = None,
    ) -> SAMDependency:
        """
        Return a broker for one resource that depends on this resource.

        The broker is initialized from the ORM for the dependent resource's own owner, who may be another user than this
        broker's. Creating it fails if the stored data no longer validates, for example for a plugin whose model was
        removed from the list of valid models. So that one broken resource does not break the resource it depends on,
        the method then logs a warning, and returns a :class:`SAMDependencyReference` instead.

        :param kind: The SAM kind of the dependent resource, e.g. ``SAMKinds.LLM_CLIENT.value``.
        :param instance: The dependent resource's Django ORM instance, which has a ``user_profile``.
        :param name: The dependent resource's manifest name. Defaults to ``instance.name``.
        :param user_profile: The dependent resource's owner. Defaults to ``instance.user_profile``.
        :returns: A broker, or a reference if the broker cannot be created.
        :raises SAMBrokerInternalError: If no broker is registered for ``kind``.
        """
        broker_class = registry.get_broker(kind)
        if broker_class is None:
            raise SAMBrokerInternalError(f"No broker for kind {kind}", thing=self.thing)
        resource_name: str = name or getattr(instance, "name")
        user_profile = user_profile or getattr(instance, "user_profile")
        try:
            return broker_class(None, name=resource_name, kind=kind, user_profile=user_profile)
        # any error in the dependent's own data. pylint: disable=W0718
        except Exception as e:
            logger.warning(
                "could not initialize the broker of %s %s, which depends on %s %s: %s",
                kind,
                resource_name,
                self.kind,
                self.name,
                e,
            )
            return SAMDependencyReference(kind=kind, name=resource_name, user_profile=user_profile)

    def dependency_brokers(self, kind: Optional[str], instances: Iterable[models.Model]) -> List[SAMDependency]:
        """
        Return a broker for each of several resources that depend on this resource.

        :param kind: The SAM kind of the resources, e.g. ``SAMKinds.LLM_CLIENT.value``, or None if each resource has a
            kind of its own, in its ``kind`` field, as a plugin's ``PluginMeta`` does.
        :param instances: The resources' Django ORM instances.
        :returns: A broker for each resource, without duplicates, or a reference if the broker cannot be created, if
            :meth:`dependency_references` is the caller, or if the resource has no owner, as an Extension, which is not
            a SAM kind. See :meth:`dependency_broker`.
        """
        unique = {instance.pk: instance for instance in instances}
        brokers: List[SAMDependency] = []
        for instance in unique.values():
            if kind:
                instance_kind = kind
            else:
                # a row that has its own kind, e.g. a PluginMeta, which models.Model doesn't declare
                row_kind = getattr(instance, "kind")
                instance_kind = getattr(row_kind, "value", row_kind)
            broker: SAMDependency
            user_profile = getattr(instance, "user_profile", None)
            if self._dependency_references_only or user_profile is None:
                name = dependent_name(instance) or str(instance.pk)
                broker = SAMDependencyReference(kind=instance_kind, name=name, user_profile=user_profile)
            else:
                broker = self.dependency_broker(instance_kind, instance)
            brokers.append(broker)
        return brokers

    def dependency_references(self) -> List[SAMDependency]:
        """
        Return the kind, name and owner of each resource that depends on this resource, without building brokers.

        The result has the same resources as :meth:`dependencies`, but a :class:`SAMDependencyReference` in place of
        each broker. It suits callers that need nothing else, such as the ``status.dependencies`` of ``describe``, and
        the check before a deletion. A built-in resource can have many dependents, and each broker costs its own queries
        and log entries.

        The dependencies are always read from the database. Those that :func:`memoized_dependencies` has stored are
        neither used nor changed.

        :returns: A reference for each dependent resource. A broker that builds its dependencies without
            :meth:`dependency_brokers` returns brokers here too.
        """
        memoized = self._dependencies
        self._dependencies = None
        self._dependency_references_only = True
        try:
            references = self.dependencies()
        finally:
            self._dependency_references_only = False
            self._dependencies = memoized
        return references

    def verify_no_dependencies(self, command: Optional[SmarterJournalCliCommands] = None) -> None:
        """
        Raise an error if other resources depend on this resource.

        Call it in :meth:`delete`, before deleting anything. It reads the current dependencies, not the memoized ones.
        The error names those that the user may read, and states only the number of the others.

        :param command: The command that is being processed.
        :raises SAMBrokerDependenciesError: If any resource depends on this one.
        """
        # the current dependencies, not those memoized by @memoized_dependencies.
        dependencies = self.dependency_references()
        if dependencies:
            visible = self.visible_dependencies(dependencies)
            names = sorted(f"{dependency.kind} {dependency.name}" for dependency in visible)
            hidden = len(dependencies) - len(visible)
            if hidden:
                names.append(
                    f"{hidden} {inflect_engine.plural('resource', hidden)} in other accounts"  # type: ignore[arg-type]
                )
            raise SAMBrokerDependenciesError(
                f"Cannot delete {self.kind} {self.name}, because these resources depend on it: {', '.join(names)}. "
                "Delete them, or remove their references to it, first.",
                thing=self.kind,
                command=command,
            )

    def visible_dependencies(self, dependencies: Optional[List[SAMDependency]] = None) -> List[SAMDependency]:
        """
        Return the dependencies that the user may read.

        A dependency may belong to another account, for example an LLMClient that uses a built-in Guardrail. Superusers
        may read every dependency, and other users those of their own account.

        :param dependencies: The dependencies to filter. Defaults to :meth:`dependencies`.
        :returns: The dependencies that the user may read.
        """
        if dependencies is None:
            dependencies = self.dependencies()
        if self.user is not None and getattr(self.user, "is_superuser", False):
            return dependencies
        visible = [dependency for dependency in dependencies if self.account and dependency.account == self.account]
        return visible

    def dependencies_status(self) -> List[SmarterDictType]:
        """
        Return the ``status.dependencies`` of a manifest: the kind and name of each dependency that the user may read.

        .. code-block:: python

            broker.dependencies_status()
            # [{"kind": "LLMClient", "name": "smarter_example"}]

        :returns: A dict with the ``kind`` and ``name`` of each dependency, sorted by both.
        """
        dependencies = self.dependency_references()
        visible = self.visible_dependencies(dependencies)
        visible_sorted = sorted(visible, key=lambda d: (str(d.kind), str(d.name)))
        status = [{"kind": dependency.kind, "name": dependency.name} for dependency in visible_sorted]
        return status
