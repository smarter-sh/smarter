"""
The fifth layer of the abstract broker: the resource's row in the database.

A name is unique only for one owner, so the Guardrail ``no_politics`` can be the user's own, one that belongs to the
administrator of their account, or one that comes with Smarter. This layer looks for it in that order, and returns the
first that the user may see.

**What it provides**

- **The resource**: ``orm_instance``, and ``orm_meta_instance``, the row that holds its name and owner. For most kinds,
  they are the same row.
- **The lookup**: ``get_owned_object()`` tries each owner in turn. ``readable_by_name()`` finds a resource among all
  those that the user can read, including the ones that a colleague shares.
- **Lists**: ``filter_by_annotation_selector()`` and ``get_model_titles()``, for each kind's ``get()``.

A subclass for a kind states its models with ``ORMModelClass``, ``ORMMetaModelClass`` and ``SerializerClass``.
"""

from abc import abstractmethod
from typing import (
    ClassVar,
    Iterator,
    Optional,
    Type,
    cast,
)

from django.db import models
from rest_framework.serializers import ModelSerializer

from smarter.apps.core.account.caching import (
    get_cached_admin_user_for_account,
    smarter_cached_objects,
)
from smarter.apps.core.account.models import (
    MetaDataWithOwnershipModel,
    UserProfile,
)
from smarter.apps.core.annotation.const import ANNOTATION_SELECTOR_PARAM
from smarter.apps.core.annotation.selectors import QuerySetType, filter_by_annotations
from smarter.apps.core.platform.models import MetaDataModel
from smarter.lib import logging
from smarter.lib.manifest.broker.error_classes import (
    SAMBrokerNotImplementedError,
)
from smarter.lib.typing import SmarterDictType

from .manifest import BrokerManifest
from .types import MetaModelT, ModelT, OwnedModelT
from .utils import should_log

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class BrokerOrm(BrokerManifest[ModelT, MetaModelT]):
    """
    The Django ORM row of the broker's resource, found by the resource's name and owner.

    It is the fifth layer of :class:`~smarter.apps.core.manifest.broker.abstract_broker_class.AbstractBroker`, and is
    used only as a part of it.

    Read :attr:`orm_instance` for the resource. It is None if there is no such resource, which is normal when a manifest
    is applied for the first time.
    """

    @property
    @abstractmethod
    def SerializerClass(self) -> Type[ModelSerializer]:
        """The Django REST Framework serializer of the resource, with which ``get`` lists the resources."""
        raise SAMBrokerNotImplementedError(message="", thing=self.thing, command=None)

    ORMMetaModelClass: ClassVar[Type[models.Model]]
    """
    The Django ORM model that holds the resource's name and owner, set by each broker class, e.g. ``Guardrail``.

    For most kinds it is the same model as :attr:`ORMModelClass`; a plugin's is its ``PluginMeta``. It is a class
    attribute, rather than a property, so that code can read it from the broker class without building a broker:
    :meth:`smarter.apps.backoffice.api.v1.cli.brokers.Brokers.owned_models` reads every kind's from the registry.
    """

    @property
    @abstractmethod
    def ORMModelClass(self) -> Type[ModelT]:
        """The Django ORM model of the broker's resource, e.g. ``Guardrail``."""
        raise SAMBrokerNotImplementedError(
            message="Subclasses must implement the ModelClass", thing=self.thing, command=None
        )

    @property
    def orm_meta_instance(self) -> Optional[MetaModelT]:
        """
        The Django ORM row that holds the resource's name and owner, or None if it was not found.

        :meth:`orm_meta_instance_setter` finds it, by the broker's name and user profile. For most kinds it is the same
        row as :attr:`orm_instance`. The two differ for a kind that keeps its name and owner in a parent model, such as
        a plugin, whose meta instance is its ``PluginMeta``.
        """
        return self._orm_meta_instance

    def orm_meta_instance_setter(self) -> None:
        """
        Find the row that holds the resource's name and owner, and keep it for :attr:`orm_meta_instance`.

        The row is looked up in :attr:`ORMMetaModelClass` by name, for each owner in the order of
        :meth:`owner_user_profiles`. If that model is also :attr:`ORMModelClass` and the ORM instance is already known,
        the instance is used without a query. If the broker has no name or user profile, the method does nothing.
        Without a match, :attr:`orm_meta_instance` is None.

        :raises SAMBrokerNotImplementedError: If the model does not inherit from ``MetaDataModel``, in which case the
            subclass must override this method.
        """
        if not self._name or not self._user_profile:
            return
        orm_instance = self._orm_instance
        same_model_class = self.ORMMetaModelClass == self.ORMModelClass
        if same_model_class and isinstance(orm_instance, self.ORMMetaModelClass):
            # ORMMetaModelClass is a class attribute, which can't name the class's MetaModelT, so a type checker
            # can't tell that an instance of it is one. Each broker class sets it to its MetaModelT.
            self._orm_meta_instance = cast(MetaModelT, orm_instance)
            return

        meta_model_class = self.ORMMetaModelClass
        if not issubclass(meta_model_class, MetaDataModel):
            raise SAMBrokerNotImplementedError(
                message=f"{meta_model_class.__name__} is not a MetaDataModel, so {self.__class__.__name__} must override orm_meta_instance_setter()",
                thing=self.thing,
                command=None,
            )
        meta_instance = self.get_owned_object(meta_model_class, "orm_meta_instance_setter")
        # an instance of ORMMetaModelClass, which each broker class sets to its MetaModelT. See above.
        self._orm_meta_instance = cast(Optional[MetaModelT], meta_instance)

    def owner_user_profiles(self) -> Iterator[Optional[UserProfile]]:
        """
        Yield the user profiles that may own the broker's resource, in the order in which to try them.

        They are the broker's user profile, that of the account's administrator, and that of the Smarter administrator.
        Each is looked up only if the resource does not belong to the one before it.

        :returns: An iterator over the user profiles.
        """
        yield self.user_profile
        account_admin_user = get_cached_admin_user_for_account(account=self.account)  # type: ignore
        account_admin_user_profile = UserProfile.get_cached_object(user=account_admin_user)  # type: ignore
        yield account_admin_user_profile
        yield smarter_cached_objects.smarter_admin_user_profile

    def get_owned_object(self, model_class: Type[OwnedModelT], caller: str) -> Optional[OwnedModelT]:
        """
        Return the row that has the broker's name, from the first owner that has one.

        The owners are tried in the order of :meth:`owner_user_profiles`. A row of another owner that the user may not
        see, such as a private one, is skipped. Finding no row is expected, for example when a manifest is applied for
        the first time. Several rows for one owner, or an unexpected error, are logged as errors, and end the search.

        :param model_class: The model in which to look up the row.
        :param caller: The calling method's name, for log messages.
        :returns: The row, or None if there is none or the search failed.
        """
        for user_profile in self.owner_user_profiles():
            try:
                owned_object = model_class.get_cached_object(name=self.name, user_profile=user_profile)
                is_own = user_profile == self.user_profile
                if not is_own and isinstance(owned_object, MetaDataWithOwnershipModel):
                    if not owned_object.is_visible_to(self.user):
                        continue
                # get_cached_object() is annotated as returning models.Model, but returns a row of
                # the class it is called on.
                return cast(OwnedModelT, owned_object)
            except model_class.MultipleObjectsReturned:
                logger.error(
                    ".%s() - Multiple %s instances found for name '%s' and user_profile '%s'. Cannot determine which one to use.",
                    caller,
                    model_class.__name__,
                    self.name,
                    user_profile,
                )
                return None
            except model_class.DoesNotExist:
                continue
            # pylint: disable=broad-except
            except Exception as e:
                logger.error(
                    ".%s() - unexpected error retrieving %s for %s owned by %s: %s",
                    caller,
                    model_class.__name__,
                    self.name,
                    user_profile,
                    e,
                    exc_info=True,
                )
                return None
        return None

    @property
    def orm_instance(self) -> Optional[ModelT]:
        """
        The Django ORM row of the broker's resource, or None if the resource does not exist.

        The row is looked up once, and then kept. If :attr:`orm_meta_instance` is a row of the same model, it is used.
        Otherwise the row is looked up by the broker's name, for each owner in the order of :meth:`owner_user_profiles`:
        the user, the account's administrator, and the Smarter administrator. A broker without a name or a user profile
        has no row.

        :returns: The row, or None.
        :raises SAMBrokerNotImplementedError: If the model does not inherit from ``MetaDataModel``, in which case the
            subclass must override this property.
        """
        if self._orm_instance:
            return self._orm_instance

        # this should work in any cases where orm_instance() is not overridden
        # by a subclass. The meta instance is the ORM instance only when both
        # are of the same model, e.g. not a plugin's PluginMeta.
        orm_meta_instance = self.orm_meta_instance
        if isinstance(orm_meta_instance, self.ORMModelClass):
            self._orm_instance = orm_meta_instance
            return self._orm_instance

        if not self.name:
            return None
        if not self.user_profile:
            return None

        model_class = self.ORMModelClass
        if not issubclass(model_class, MetaDataModel):
            raise SAMBrokerNotImplementedError(
                message=f"{model_class.__name__} is not a MetaDataModel, so {self.__class__.__name__} must override orm_instance",
                thing=self.thing,
                command=None,
            )
        orm_instance = self.get_owned_object(model_class, "orm_instance")
        self._orm_instance = orm_instance
        if orm_instance is None:
            return None
        if isinstance(orm_instance, self.ORMMetaModelClass):
            # an instance of ORMMetaModelClass, which each broker class sets to its MetaModelT. See
            # orm_meta_instance_setter().
            self._orm_meta_instance = cast(MetaModelT, orm_instance)
        else:
            self.orm_meta_instance_setter()

        return self._orm_instance

    def readable_by_name(
        self,
        model_class: Type[MetaDataWithOwnershipModel],
        owned: Optional[MetaDataWithOwnershipModel],
        name: Optional[str] = None,
    ) -> Optional[MetaDataWithOwnershipModel]:
        """
        Return the resource to describe: the user's own, or else another one of that name that the user may read.

        ``get`` lists every resource that the user may read, including the shared ones, such as the built-in Guardrails,
        and ``describe`` must find each of them by the name that ``get`` returned. Don't use this method for ``apply``
        or ``delete``, which act only on the user's own resource.

        :param model_class: The resource's Django model.
        :param owned: The user's own resource of this name, if any.
        :param name: The resource's name. Defaults to the broker's name.
        :returns: The resource, or None if the user may read none of this name.
        """
        if owned is not None:
            return owned
        name = name or self.name
        if not name or not self.user_profile:
            return None
        readable = model_class.objects.with_read_permission_for(self.user_profile.user)  # type: ignore[attr-defined]
        resource = readable.filter(name=name).order_by("pk").first()
        return resource

    def filter_by_annotation_selector(self, queryset: QuerySetType, kwargs: SmarterDictType) -> QuerySetType:
        """
        Filter a ``get`` command's resources by the annotation selector in its query parameters.

        The selector is the ``annotation`` query parameter, which may be repeated, e.g.
        ``?annotation=acme.com/crm-account-id=A-10042&annotation=!acme.com/archived``. Every
        requirement must match. See :mod:`smarter.apps.core.annotation.selectors`.

        :param queryset: The resources that the requester may read.
        :param kwargs: The ``get`` command's keyword arguments, which hold the query parameters.
        :raises smarter.apps.core.annotation.validation.SmarterAnnotationError: If the selector is invalid, which is a 400.
        :returns: The resources that match the selector.
        """
        return filter_by_annotations(queryset, kwargs.get(ANNOTATION_SELECTOR_PARAM))

    # pylint: disable=W0212
    def get_model_titles(self, serializer: ModelSerializer) -> Optional[list[dict[str, str]]]:
        """
        Return the names and types of a serializer's fields, from which the CLI builds the columns of a ``get`` table.

        The names are in camelCase, to match the keys of the items that :meth:`get` returns.

        :param serializer: An instance of the resource's serializer.
        :returns: A dict with the ``name`` and the ``type`` of each field, e.g. ``{"name": "createdAt", "type":
            "DateTimeField"}``.
        """
        fields_and_types: list[dict[str, str]] = []
        for field_name, field in serializer.fields.items():
            # the field name is camelCased to match the keys of the camelCased items that get() returns
            item = {"name": self.to_camel_case(field_name), "type": type(field).__name__}
            if isinstance(item, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in item.items()):
                fields_and_types.append(item)
            else:
                logger.warning(
                    "skipping field %s: expected dict with str keys and str values but got: %s",
                    field_name,
                    item,
                )
        return fields_and_types
