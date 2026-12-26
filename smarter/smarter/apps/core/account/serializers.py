"""
The REST serializers of the Account app, and the base serializer of every resource that a user owns.

A resource list of the web console needs more than the fields of its model: who owns each row, whether the user may
delete it, and where to load its details from. :class:`MetaDataWithOwnershipModelSerializer` adds these to the
serializer of every kind of resource, so that all lists work in the same way.

**What it provides**

- **The base serializer**: :class:`MetaDataWithOwnershipModelSerializer`, which adds ``user_profile``, ``can_delete``
  and ``detail_url``. :func:`user_can_delete` decides ``can_delete``, and the api contracts of the resources also call
  it.
- **Full serializers**: :class:`UserSerializer`, :class:`AccountSerializer`, :class:`AccountContactSerializer` and
  :class:`BudgetSerializer`.
- **Embedded serializers**: :class:`UserMiniSerializer`, :class:`AccountMiniSerializer` and
  :class:`UserProfileSerializer`, which identify a resource's owner within the resource's own response.

**How it works**

A kind's serializer names its SAM kind, and inherits the rest:

.. code-block:: python

    class GuardrailSerializer(MetaDataWithOwnershipModelSerializer):
        class Meta:
            model = Guardrail
            kind = "Guardrail"
            fields = "__all__"

For each row, ``can_delete`` is True if the user has ownership permission for the resource, and the kind's broker finds
no other resource that depends on it. The ownership of a whole page of rows is read with one query.
"""

from collections.abc import Iterable, MutableMapping
from typing import List, Optional, Set, Union

from rest_framework import serializers

from smarter.apps.core.platform import services
from smarter.apps.core.platform.sam import registry
from smarter.apps.core.platform.serializers import MetaDataModelSerializer
from smarter.lib import logging
from smarter.lib.django.camel_case_serializer import (
    SmarterCamelCaseSerializer,
)

from .models import (
    Account,
    AccountContact,
    Budget,
    User,
    UserProfile,
)

logger = logging.getSmarterLogger(__name__)


class UserSerializer(MetaDataModelSerializer):
    """
    A user's identity and platform roles, in camelCase: the full form of a User in the REST API.

    The User broker's ``get`` command and the ``whoami`` command return it. It holds a chosen set of fields, never the
    password. ``is_staff`` and ``is_superuser`` are Django's own flags. The role of an account's administrator,
    ``is_account_admin``, belongs to the user's profile, so it isn't here.

    **Example usage**::

        from smarter.apps.core.account.serializers import UserSerializer

        data = UserSerializer(user).data

    .. seealso::

        :class:`UserMiniSerializer`, for a user within another resource's response.
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "first_name",
            "last_name",
            "email",
            "is_staff",
            "is_superuser",
        ]  # add more fields if needed


class UserMiniSerializer(SmarterCamelCaseSerializer):
    """
    A user's username and email address: the short, read-only form of a User within another resource's response.

    :class:`UserProfileSerializer` embeds it as ``user``, so it appears in every resource that has an owner. It leaves
    out the user's name and roles.

    .. seealso::

        :class:`UserSerializer`, for all of a user's fields.
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        model = User
        fields = [
            "username",
            "email",
        ]

        read_only_fields = fields


class AccountSerializer(MetaDataModelSerializer):
    """
    Every field of an Account, in camelCase, its contact details and sharing settings included.

    The ``whoami`` command returns it for the user's own account, and ``manage.py get_accounts`` for all of them.
    Because it includes the address and the phone number, use :class:`AccountMiniSerializer` where another account's
    users can read the response.

    **Example usage**::

        from smarter.apps.core.account.serializers import AccountSerializer

        data = AccountSerializer(account).data
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        model = Account
        fields = "__all__"


class BudgetSerializer(MetaDataModelSerializer):
    """
    Every field of a :class:`~smarter.apps.core.account.models.Budget`, with the state of its enforcement.

    The Budget broker's ``get`` command and the web console's Budget list return it. It adds three fields that the model
    doesn't have:

    - ``resources``: the number of resources that the budget is attached to.
    - ``locked``: the number of those that a lock blocks now.
    - ``manifest_url``: the URL of the page that shows the budget's manifest.

    ``resources`` and ``locked`` each run a query per budget.

    **Example usage**::

        from smarter.apps.core.account.serializers import BudgetSerializer

        data = BudgetSerializer(budget).data
    """

    resources = serializers.SerializerMethodField()
    locked = serializers.SerializerMethodField()
    manifest_url = serializers.SerializerMethodField()

    # pylint: disable=missing-class-docstring
    class Meta:
        model = Budget
        fields = "__all__"

    def get_resources(self, obj: Budget) -> int:
        """
        Return the number of resources that a Budget is attached to.

        :param obj: The Budget.
        :returns: The number of its active constraints.
        """
        return obj.constraints.filter(is_active=True).count()  # type: ignore[attr-defined]

    def get_manifest_url(self, obj: Budget) -> str:
        """
        Return the URL of a Budget's detail view, which renders its manifest.

        :param obj: The Budget.
        :returns: The URL's path.
        """
        # pylint: disable=C0415
        from django.urls import reverse

        from .views.budget.urls import BudgetReverseNames

        return reverse(
            f"{BudgetReverseNames.namespace}:{BudgetReverseNames.detailview}", kwargs={"hashed_id": obj.hashed_id}
        )

    def get_locked(self, obj: Budget) -> int:
        """
        Return the number of a Budget's resources that are locked.

        :param obj: The Budget.
        :returns: The number of its active constraints that have a lock.
        """
        return obj.constraints.filter(is_active=True, locks__isnull=False).distinct().count()  # type: ignore[attr-defined]


class AccountMiniSerializer(SmarterCamelCaseSerializer):
    """
    An account's number alone: the short form of an Account within another resource's response.

    :class:`UserProfileSerializer` and :class:`AccountContactSerializer` embed it as ``account``. The account number
    identifies the account without disclosing its company name or address.

    .. seealso::

        :class:`AccountSerializer`, for all of an account's fields.
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        model = Account
        fields = ("account_number",)


class UserProfileSerializer(SmarterCamelCaseSerializer):
    """
    The owner of a resource: a UserProfile as its user and its account, each in short form.

    :class:`MetaDataWithOwnershipModelSerializer` embeds it as ``user_profile`` in every resource that has an owner. The
    profile's own fields, such as its language and image, are left out.

    **Example data**::

        {"user": {"username": "jane", "email": "jane@example.com"}, "account": {"accountNumber": "1234-5678-9012"}}
    """

    user = UserMiniSerializer()
    account = AccountMiniSerializer()

    # pylint: disable=missing-class-docstring
    class Meta:
        model = UserProfile
        fields = (
            "user",
            "account",
        )


class AccountContactSerializer(SmarterCamelCaseSerializer):
    """
    Every field of an :class:`~smarter.apps.core.account.models.AccountContact`, read-only.

    A contact is a person whom an account's notices are sent to, who doesn't need to be a user. The fields include when
    they were sent the welcome email and the Slack invitation, and when they unsubscribed. ``account`` is reduced to the
    account number.

    All fields are read-only, because creating a contact sends an email: :meth:`get_fields` marks each of them.
    """

    account = AccountMiniSerializer()

    # pylint: disable=missing-class-docstring
    class Meta:
        model = AccountContact
        fields = "__all__"

    def get_fields(self):
        """
        Return the serializer's fields, with every one marked as read-only.

        :returns: The fields, by name.
        """
        fields = super().get_fields()
        for field in fields.values():
            field.read_only = True
        return fields


def user_can_delete(obj, kind: Optional[str], user: object, owned_pks: Optional[Set] = None) -> bool:
    """
    Return True if a user may delete a resource now.

    The user must have ownership permission for the resource, as in
    :meth:`~smarter.apps.core.account.models.MetaDataWithOwnershipModelManager.with_ownership_permission_for`, and no
    other resource may depend on it, as in the ``has_dependents()`` of the kind's broker. It is the ``canDelete`` of the
    resource's api responses, e.g. :meth:`MetaDataWithOwnershipModelSerializer.get_can_delete`.

    .. note::

        A resource list calls this for every row that it shows, so it doesn't instantiate a broker. It calls
        ``has_dependents()`` on the broker's class, which runs a few ``EXISTS`` queries.

    :param obj: The resource, a :class:`~smarter.apps.core.account.models.MetaDataWithOwnershipModel`.
    :param kind: The resource's SAM kind, e.g. LLMClient, which determines its broker.
    :param user: The user, e.g. the request's user. Anything that is not a :class:`User`, e.g. an
        anonymous user or None, may delete nothing.
    :param owned_pks: The primary keys of the resources that the user has ownership permission for,
        among those of a list's page, so that a page needs one query rather than one per row. None queries
        the database for this resource alone.
    :returns: True if the user may delete the resource. False if the kind has no broker, or if checking the
        dependencies fails, which is logged.
    """
    broker_class = registry.get_broker(kind) if kind else None
    if broker_class is None or not isinstance(user, User):
        return False
    if owned_pks is not None:
        if obj.pk not in owned_pks:
            return False
    elif not type(obj).objects.with_ownership_permission_for(user).filter(pk=obj.pk).exists():
        return False
    try:
        return not broker_class.has_dependents(obj)
    # e.g. a broker that does not implement dependents(). pylint: disable=W0718
    except Exception as e:
        logger.warning(
            "could not check the dependencies of %s %s: %s",
            kind,
            obj.name,
            e,
        )
        return False


class MetaDataWithOwnershipModelSerializer(MetaDataModelSerializer):
    """
    The base serializer of every resource that a user owns: it adds the owner, and what the user can do with it.

    Subclass it for a model that extends :class:`~smarter.apps.core.account.models.MetaDataWithOwnershipModel`, and set
    ``Meta.kind`` to the resource's SAM kind. The web console's lists and the brokers' ``get`` commands use the
    subclasses.

    **Fields that it adds**

    - ``user_profile``: the owner, in the short form of :class:`UserProfileSerializer`.
    - ``can_delete``: True if the authenticated user may delete the resource now: they have ownership permission for it,
      and no other resource depends on it. It is always False without ``Meta.kind``, unless the resource has a ``kind``
      of its own, or without a ``request`` in the serializer's context.
    - ``detail_url``: the URL of the resource's detail
      (:class:`smarter.apps.backoffice.console.views.api.resource_detail.ResourceDetailView`): its manifest, the
      resources that it uses, and those that use it. A web console list shows the detail when one of its rows is chosen.

    Every subclass includes ``can_delete`` and ``detail_url``, whatever its ``Meta.fields``.
    """

    user_profile = UserProfileSerializer(read_only=True)
    can_delete = serializers.SerializerMethodField()
    detail_url = serializers.SerializerMethodField()

    # pylint: disable=missing-class-docstring
    class Meta(MetaDataModelSerializer.Meta):
        fields: Union[str, list[str]] = "__all__"
        read_only_fields = getattr(MetaDataModelSerializer.Meta, "read_only_fields", [])

        # mcdaniel apr-2026: this is an abstract base serializer. if i understand this
        # correctly, the child serializers will override the Meta class and thus this will not be used.
        # and at any rate, setting the model there it seems to break Sphinx.
        # ----------------------------------------------------------------------------------------
        # model = MetaDataModel
        # abstract = True

    def get_field_names(self, declared_fields, info) -> List[str]:
        """
        Return the field names to serialize, always including ``can_delete`` and ``detail_url``.

        DRF omits an inherited declared field from a subclass whose ``Meta.fields`` is a list
        that does not name it, so they are added here for every subclass.

        :param declared_fields: The fields that are declared on the serializer, by name.
        :param info: DRF's description of the model's fields.
        :returns: The field names.
        """
        field_names = list(super().get_field_names(declared_fields, info))
        for name in ("can_delete", "detail_url"):
            if name not in field_names:
                field_names.append(name)
        return field_names

    def kind_of(self, obj) -> Optional[str]:
        """
        Return a resource's SAM kind: the serializer's ``Meta.kind``, or the resource's own ``kind``, as a plugin has.

        :param obj: The resource.
        :returns: The kind, e.g. ``Guardrail``, or None if neither is set.
        """
        obj_kind = getattr(obj, "kind", None)
        return getattr(self.Meta, "kind", None) or getattr(obj_kind, "value", obj_kind)

    def get_detail_url(self, obj) -> Optional[str]:
        """
        Return the URL of a resource's detail, from its kind and record locator.

        :param obj: The resource.
        :returns: The URL, e.g. ``/api/web/console/resource/Guardrail/guardrail-rMTAwx/``, or None if the resource's
            kind is unknown, or the resource has no record locator.
        """
        # the dashboard serves a resource's detail: see smarter.apps.core.platform.services.
        retval = services.resource_detail_url(self.kind_of(obj), getattr(obj, "record_locator", None))
        return retval

    def get_can_delete(self, obj) -> bool:
        """
        Return True if the authenticated user may delete a resource now.

        The user must have ownership permission for the resource, and no other resource may depend on it. See
        :func:`user_can_delete`.

        :param obj: The resource.
        :returns: True if the user may delete the resource. False if the serializer has no request in
            its context, or the resource's kind is unknown.
        """
        request = self.context.get("request")
        user = getattr(request, "user", None) if request is not None else None
        return user_can_delete(obj, self.kind_of(obj), user, owned_pks=self._owned_pks_of_page(obj, user))

    def _owned_pks_of_page(self, obj, user) -> Optional[Set]:
        """
        Return the primary keys of the rows of a list's page that the user has ownership permission for.

        When this serializer is the child of a list serializer (``many=True``), it queries the database
        once for every row of the page, and keeps the result in the shared serializer context.
        Otherwise it returns None, and :func:`user_can_delete` checks the one resource.

        :param obj: The resource being serialized.
        :param user: The request's user.
        :returns: The primary keys, or None.
        """
        parent = self.parent
        rows: Iterable = ()
        if isinstance(parent, serializers.ListSerializer) and isinstance(parent.instance, Iterable):
            rows = parent.instance
        else:
            return None
        if not isinstance(user, User):
            return None
        cache_key = f"_owned_pks.{type(obj).__module__}.{type(obj).__qualname__}.{user.pk}"
        context = self.context
        owned_pks = context.get(cache_key)
        if owned_pks is None:
            pks = [row.pk for row in rows if isinstance(row, type(obj))]
            owned_pks = set(
                type(obj).objects.with_ownership_permission_for(user).filter(pk__in=pks).values_list("pk", flat=True)
            )
            # the root serializer's context is a dict, shared by every row of the page.
            if isinstance(context, MutableMapping):
                context[cache_key] = owned_pks
        return owned_pks
