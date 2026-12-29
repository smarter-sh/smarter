# pylint: disable=W0718,R0904
"""
The Budget broker: how the ``smarter`` command line manages spending limits.

LLM providers charge for every token. A budget states how much a student, an application or a whole project may spend,
and what happens when the money runs out. An administrator can write it in a manifest, together with the list of people
and resources to which it applies, and this module makes the platform match it.

:class:`SAMBudgetBroker` translates between the manifest and two Django models: the ``Budget``, which contains the
limits, and a ``ResourceConstraint`` for each resource to which the budget is attached. It doesn't enforce the limits:
:mod:`smarter.apps.core.account.models.budget` does.

**How it works**

For example, a superuser applies a budget whose ``spec.resources`` lists the user ``student1`` and the LLMClient
``stackademy_sql``:

1. :meth:`~SAMBudgetBroker.resolve_locator` finds each of them, and returns its record locator, such as
   ``llmclient-rc2x``. If one doesn't exist, nothing is saved.
2. :meth:`~SAMBudgetBroker.apply` saves the ``Budget``, attaches it to both, and detaches it from anything else.
3. A week later, the superuser runs ``smarter describe``, and :meth:`~SAMBudgetBroker.status_for` reports what each of
   the two has spent.
4. The student leaves the course. The superuser removes the entry from the manifest and applies it again, and the budget
   no longer applies to the student.

**Who may do what**

A budget has no owner. Only a superuser may ``apply`` or ``delete`` one. Anyone may ``get`` and ``describe`` a budget
that is attached to something whose budgets they may see, and sees only those entries in it.
:func:`~smarter.apps.core.account.models.budget.is_visible` decides which ones.
"""

import datetime
from decimal import Decimal
from typing import List, Optional, Type

from django.db import transaction
from django.http import HttpRequest
from rest_framework.serializers import ModelSerializer
from smarter_types import SAMKinds

from smarter.apps.core.account.models import (
    Account,
    Budget,
    ResourceConstraint,
    UserProfile,
)
from smarter.apps.core.account.models.budget import (
    is_visible,
    resolve_resource,
    resource_model,
    resource_to_manifest,
)
from smarter.apps.core.account.serializers import BudgetSerializer
from smarter.apps.core.identity.manifest.models.budget.const import MANIFEST_KIND
from smarter.apps.core.identity.manifest.models.budget.metadata import SAMBudgetMetadata
from smarter.apps.core.identity.manifest.models.budget.model import SAMBudget
from smarter.apps.core.identity.manifest.models.budget.spec import (
    SAMBudgetSpec,
    SAMBudgetSpecConfig,
    SAMBudgetSpecResource,
)
from smarter.apps.core.identity.manifest.models.budget.status import (
    SAMBudgetStatus,
    SAMBudgetStatusResource,
)
from smarter.apps.core.identity.signals import broker_ready
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.manifest.broker import (
    AbstractBroker,
    SAMDependency,
    SAMDependents,
    memoized_dependencies,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.broker import (
    SAMBrokerError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
    SAMBrokerNotReadyError,
)
from smarter.lib.manifest.enum import (
    SAMKeys,
    SAMMetadataKeys,
    SCLIResponseGet,
    SCLIResponseGetData,
)
from smarter.lib.typing import SmarterDictType, required

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING, SmarterWaffleSwitches.MANIFEST_LOGGING]
)

MAX_RESULTS = 1000

CONFIG_FIELDS = {
    # manifest spec.config field: Django ORM Budget field
    "unit": "unit",
    "period": "period",
    "periodicLimit": "periodic_limit",
    "absoluteLimit": "absolute_limit",
    "duration": "duration",
    "action": "action",
    "warningThreshold": "warning_threshold",
    "message": "message",
}
"""The fields of the manifest's ``spec.config``, each with the ``Budget`` field to which it corresponds."""


class SAMBudgetBrokerError(SAMBrokerError):
    """
    Raised when a command on a budget cannot be completed, for example because a listed resource does not exist.

    The API returns the message to the client as a journaled error response, so it must be written for the person who
    ran the command. More specific conditions, such as a budget that does not exist, raise a subclass of
    :class:`~smarter.lib.manifest.broker.SAMBrokerError` of their own.
    """

    @property
    def get_formatted_err_message(self):
        """The prefix that identifies the Budget broker in the text of its errors."""
        return "Smarter API Budget Manifest Broker Error"


class SAMBudgetBroker(AbstractBroker[Budget, Budget]):
    """
    The broker of Budget manifests, with which an administrator decides who may spend how much.

    A budget is a limit, such as $10 a month, and applies to people and resources, such as the students of a course or
    an LLMClient. The broker creates and changes budgets from manifests, lists them, deletes them, and describes one
    together with what has been spent. The API creates one broker for each request.

    It converts between Budget manifests and the :class:`~smarter.apps.core.account.models.Budget` model, with its
    :class:`~smarter.apps.core.account.models.ResourceConstraint` attachments. ``spec.resources`` is declarative:
    :meth:`apply` attaches the budget to the resources in the list, and detaches it from all others.

    **Commands**

    - :meth:`apply` and :meth:`delete` are for superusers only.
    - :meth:`get` and :meth:`describe` return only the budgets, and the resources, that the user may see.
    - :meth:`example_manifest` returns a complete example, and :meth:`logs` always returns empty logs.
    - :meth:`deploy`, :meth:`undeploy` and :meth:`prompt` raise
      :class:`~smarter.lib.manifest.broker.SAMBrokerNotImplementedError`.

    A budget has no owner, so the broker finds it by name alone, with :attr:`budget`, instead of by owner as the
    abstract broker does.
    """

    _manifest: Optional[SAMBudget] = None
    _pydantic_model: Type[SAMBudget] = SAMBudget
    _budget: Optional[Budget] = None
    _name: Optional[str] = None
    _ready: bool = False

    def __init__(self, *args, **kwargs) -> None:
        """
        Initialize the broker, and log at DEBUG whether it is ready.

        :param args: The positional arguments of :class:`~smarter.apps.core.manifest.broker.AbstractBroker`.
        :param kwargs: Its keyword arguments, e.g. ``name`` or ``manifest``.
        """
        super().__init__(*args, **kwargs)
        logger.debug(
            "broker for %s %s is %s.",
            self.kind,
            self.name,
            self.ready_state,
        )

    @property
    def SerializerClass(self) -> Type[ModelSerializer]:
        """The serializer of the rows of ``get``, :class:`~smarter.apps.core.account.serializers.BudgetSerializer`."""
        return BudgetSerializer

    @property
    def ready(self) -> bool:
        """
        Whether the broker has a manifest or an account.

        The first time that it is True, the broker sends the ``broker_ready`` signal.
        """
        if self._ready:
            return self._ready
        if self.manifest is not None or self.account is not None:
            self._ready = True
            self.send_broker_ready(broker_ready)
        return self._ready

    @property
    def orm_meta_instance(self) -> Optional[Budget]:
        """
        The budget, or None if it does not exist yet.

        A budget has no owner, so this property overrides the base class's lookup by owner.
        """
        return self.budget

    @property
    def orm_instance(self) -> Optional[Budget]:
        """The budget, or None if it does not exist yet."""
        return self.budget

    @property
    def is_superuser(self) -> bool:
        """Whether the broker's user is a superuser."""
        return bool(self.user_profile and self.user_profile.user.is_superuser)

    @property
    def budget(self) -> Optional[Budget]:
        """
        The budget with the broker's name, or None if it does not exist yet.

        Reading the property never creates a budget. Only :meth:`apply` does.
        """
        if self._budget:
            return self._budget
        if not self.name:
            return None
        self._budget = Budget.objects.filter(name=self.name).first()
        return self._budget

    def is_visible_budget(self, budget: Budget) -> bool:
        """
        Return whether the user may see a budget.

        :param budget: The budget.
        :returns: True for a superuser, and for a budget that is attached to a resource whose budgets the user may see.
        """
        if self.is_superuser:
            return True
        if not self.user_profile:
            return False
        return any(
            is_visible(self.user_profile, locator)
            for locator in budget.constraints.values_list("resource_locator", flat=True)  # type: ignore[attr-defined]
        )

    # -------------------------------------------------------------------------
    # resources
    # -------------------------------------------------------------------------
    def resolve_account(self, account_number: Optional[str]) -> Account:
        """
        Return the account to which a resource in the manifest belongs.

        :param account_number: The entry's ``accountNumber``, or None for the account of whoever made the request.
        :returns: The account.
        :raises SAMBudgetBrokerError: If no account has the number, or there is neither a number nor a requester's
            account.
        """
        if not account_number:
            if not self.account:
                raise SAMBudgetBrokerError("An accountNumber is required.", thing=self.kind)
            return self.account
        account = Account.objects.filter(account_number=account_number).first()
        if account is None:
            raise SAMBudgetBrokerError(f"Account {account_number} not found.", thing=self.kind)
        return account

    def resolve_locator(self, resource: SAMBudgetSpecResource) -> str:
        """
        Return the record locator of a resource that the manifest lists.

        A User entry resolves to the user's profile in the entry's account, to which the user's charges are made.

        :param resource: The entry of ``spec.resources``.
        :returns: The record locator, such as ``llmclient-rc2x``.
        :raises SAMBudgetBrokerError: If the resource, or its account, does not exist.
        """
        if resource.recordLocator:
            if resolve_resource(resource.recordLocator) is None:
                raise SAMBudgetBrokerError(f"Resource {resource.recordLocator} not found.", thing=self.kind)
            return resource.recordLocator
        if resource.kind == SAMKinds.ACCOUNT.value:
            account = Account.objects.filter(account_number=resource.name).first()
            if account is None:
                raise SAMBudgetBrokerError(f"Account {resource.name} not found.", thing=self.kind)
            return account.record_locator
        account = self.resolve_account(resource.accountNumber)
        if resource.kind == SAMKinds.USER.value:
            user_profile = UserProfile.objects.filter(user__username=resource.name, account=account).first()
            if user_profile is None:
                raise SAMBudgetBrokerError(
                    f"User {resource.name} not found in account {account.account_number}.", thing=self.kind
                )
            return user_profile.record_locator
        model = resource_model(str(resource.kind))
        instance = model.objects.filter(name=resource.name, user_profile__account=account).order_by("pk").first()
        if instance is None:
            raise SAMBudgetBrokerError(
                f"{resource.kind} {resource.name} not found in account {account.account_number}.", thing=self.kind
            )
        return instance.record_locator

    # -------------------------------------------------------------------------
    # conversions
    # -------------------------------------------------------------------------
    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the manifest's ``metadata`` and ``spec.config`` into the fields of a ``Budget``.

        ``spec.resources`` is not included, because the attachments are rows of their own.

        :returns: The fields' values, by their snake_case names.
        :raises SAMBrokerNotReadyError: If the broker has no manifest, or no user profile.
        """
        if not self.manifest:
            raise SAMBrokerNotReadyError(f"Manifest not loaded for {self.kind} broker.", thing=self.kind)
        config = self.manifest.spec.config
        retval = {**super().manifest_to_django_orm()}
        retval.pop("user_profile", None)
        for manifest_field, orm_field in CONFIG_FIELDS.items():
            retval[orm_field] = getattr(config, manifest_field)
        retval["message"] = retval["message"] or ""
        return retval

    def status_for(self, budget: Budget) -> list[SmarterDictType]:
        """
        Return what each of a budget's resources has spent, for the manifest's ``status``.

        :param budget: The budget.
        :returns: One dictionary, with the fields of ``SAMBudgetStatusResource``, for each resource whose budgets the
            user may see, in the order of their record locators.
        """
        retval = []
        for constraint in budget.constraints.select_related("budget").order_by("resource_locator"):  # type: ignore[attr-defined]
            if not self.is_superuser and not (
                self.user_profile and is_visible(self.user_profile, constraint.resource_locator)
            ):
                continue
            status = constraint.status()
            retval.append(
                SAMBudgetStatusResource(
                    recordLocator=constraint.resource_locator,
                    isActive=constraint.is_active,
                    startDate=constraint.start_date,
                    expiresAt=status["expires_at"],
                    periodicActual=status["periodic_actual"],
                    periodicPercent=status["periodic_percent"],
                    absoluteActual=status["absolute_actual"],
                    absolutePercent=status["absolute_percent"],
                    isLocked=status["is_locked"],
                    lockReason=status["lock_reason"],
                ).model_dump()
            )
        return retval

    def django_orm_to_manifest_dict(self) -> Optional[SmarterDictType]:
        """
        Return the budget as a manifest, including its status.

        Only the resources whose budgets the user may see are listed.

        :returns: The manifest as a dictionary, or None if the budget does not exist.
        """
        budget = self.budget
        if not budget:
            return None
        config = {manifest_field: getattr(budget, orm_field) for manifest_field, orm_field in CONFIG_FIELDS.items()}
        config["message"] = config["message"] or None
        locators = budget.constraints.filter(is_active=True).values_list("resource_locator", flat=True)  # type: ignore[attr-defined]
        resources = [
            SAMBudgetSpecResource(**resource_to_manifest(locator))
            for locator in locators
            if self.is_superuser or (self.user_profile and is_visible(self.user_profile, locator))
        ]
        meta = SAMBudgetMetadata(
            name=budget.name,
            description=budget.description,
            version=budget.version,
            tags=budget.tags_list,
            annotations=budget.annotations,
        )
        status = SAMBudgetStatus(
            recordLocator=budget.record_locator,
            created=required(budget.created_at, "budget.created_at"),
            modified=required(budget.updated_at, "budget.updated_at"),
            resources=self.status_for(budget),  # type: ignore[arg-type]
        )
        model = SAMBudget(
            apiVersion=self.api_version,
            kind=self.kind,
            metadata=meta,
            spec=SAMBudgetSpec(config=SAMBudgetSpecConfig(**config), resources=resources),
            status=status,
        )
        return model.model_dump()

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def formatted_class_name(self) -> str:
        """The name of the broker's class and the id of the instance, formatted for log messages."""
        return self.formatted_text(f"{SAMBudgetBroker.__name__}[{id(self)}]")

    @property
    def kind(self) -> str:
        """The SAM kind that the broker handles, ``Budget``."""
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMBudget]:
        """
        The manifest that the client sent, or None if the request has none.

        Unlike the Account and User brokers, this one does not build a manifest from the database here.
        :meth:`django_orm_to_manifest_dict` does that.

        :raises SAMBudgetBrokerError: If the stored manifest is not a ``SAMBudget``.
        :raises pydantic.ValidationError: If the request's manifest is not valid.
        """
        if self._manifest:
            if not isinstance(self._manifest, SAMBudget):
                raise SAMBudgetBrokerError("Cached manifest is not a SAMBudget instance", thing=self.kind)
            return self._manifest
        if self.manifest_data is not None:
            self._manifest = SAMBudget.model_validate(self.manifest_sections)
        return self._manifest

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    ORMMetaModelClass = Budget
    """The Django model that holds the name of a budget, :class:`Budget` itself.

    A budget has no owner.
    """

    @property
    def ORMModelClass(self) -> Type[Budget]:
        """The Django model of a budget, :class:`~smarter.apps.core.account.models.Budget`."""
        return Budget

    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example of a Budget manifest: a student's monthly allowance.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :returns: The journaled response, whose data is the example manifest.
        """
        command = SmarterJournalCliCommands(self.example_manifest.__name__)
        meta_data = SAMBudgetMetadata(
            name="student_monthly_allowance",
            description="Each student may spend $10 a month on AI, and $100 in total.",
            version="1.0.0",
            tags=["example", "education"],
            annotations={"smarter.sh/budget/purpose": "example"},
        )
        config = SAMBudgetSpecConfig(
            unit="cost",
            period="month",
            periodicLimit=Decimal("10.00"),
            absoluteLimit=Decimal("100.00"),
            action="block",
            warningThreshold=80,
            message="You have used this month's AI allowance. It renews on the 1st of next month.",
        )
        resources = [
            SAMBudgetSpecResource(kind="User", name="student1"),
            SAMBudgetSpecResource(kind="LLMClient", name="stackademy_sql"),
        ]
        status = SAMBudgetStatus(
            recordLocator="budget-abc123",
            created=datetime.datetime.now(),
            modified=datetime.datetime.now(),
        )
        model = SAMBudget(
            apiVersion=self.api_version,
            kind=self.kind,
            metadata=meta_data,
            spec=SAMBudgetSpec(config=config, resources=resources),
            status=status,
        )
        return self.json_response_ok(command=command, data=model.model_dump())

    def get(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the budgets that the user may see, in the order of their names.

        At most ``MAX_RESULTS`` budgets are examined, before those that the user may not see are removed.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: The command's parameters. ``name`` limits the result to one budget, and an annotation selector to
            those that match.
        :returns: The journaled response, with the titles of the columns and one item for each budget.
        :raises SAMBrokerNotReadyError: If the broker has no user profile.
        """
        command = SmarterJournalCliCommands(self.get.__name__)
        name = self.clean_cli_param(
            param=kwargs.get(SAMMetadataKeys.NAME.value, None),
            param_name="name",
            url=self.smarter_build_absolute_uri(request),
        )
        if self.user_profile is None:
            raise SAMBrokerNotReadyError("user_profile is not set.")
        budgets = Budget.objects.all()
        if name:
            budgets = budgets.filter(name=name)
        budgets = self.filter_by_annotation_selector(budgets, kwargs)
        items = [
            self.to_camel_case(BudgetSerializer(budget).data)
            for budget in budgets.order_by("name")[:MAX_RESULTS]
            if self.is_visible_budget(budget)
        ]
        data = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMMetadataKeys.NAME.value: name,
            SAMKeys.METADATA.value: {"count": len(items)},
            SCLIResponseGet.KWARGS.value: kwargs,
            SCLIResponseGet.DATA.value: {
                SCLIResponseGetData.TITLES.value: self.get_model_titles(serializer=BudgetSerializer()),
                SCLIResponseGetData.ITEMS.value: items,
            },
        }
        return self.json_response_ok(command=command, data=data)

    def apply(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Create or update the budget, attach it to the resources in the manifest, and detach it from all others.

        All of the changes are saved in one transaction. A resource that remains in the list keeps the date from which
        its spending is counted. Detaching the budget from a resource also removes the locks that block it.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :returns: The journaled response, whose data identifies the budget by API version, kind and name.
        :raises SAMBrokerNotReadyError: If the broker has no manifest.
        :raises SAMBudgetBrokerError: If the user is not a superuser, a listed resource does not exist, or the budget
            cannot be saved.
        """
        command = SmarterJournalCliCommands(self.apply.__name__)
        if not self.ready or not self.manifest:
            raise SAMBrokerNotReadyError(
                f"{self.kind} {self.name} broker is not ready", thing=self.kind, command=command
            )
        if not self.is_superuser:
            raise SAMBudgetBrokerError(f"Only superusers may apply a {self.kind}.", thing=self.kind, command=command)
        data = self.manifest_to_django_orm()
        tags = data.pop("tags", None) or []
        for field in ("id", "created_at", "updated_at"):
            data.pop(field, None)
        locators = list(dict.fromkeys(self.resolve_locator(resource) for resource in self.manifest.spec.resources))
        with transaction.atomic():
            budget = self.budget
            if budget is None:
                budget = Budget(**data)
            else:
                for key, value in data.items():
                    setattr(budget, key, value)
            try:
                budget.save()
                budget.tags.set(tags)
                ResourceConstraint.objects.filter(budget=budget).exclude(resource_locator__in=locators).delete()
                for locator in locators:
                    budget.attach(locator)
            except Exception as e:
                raise SAMBudgetBrokerError(
                    f"Failed to apply {self.kind} {self.manifest.metadata.name}: {e}", thing=self.kind, command=command
                ) from e
        self._budget = budget
        self.cache_invalidations()
        return self.json_response_ok(command=command, data=self.command_result())

    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Raise an exception, because a budget cannot be prompted.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="Prompt not implemented", thing=self.kind, command=command)

    def describe(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the budget as a manifest, with what each of its resources has spent.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :returns: The journaled response, whose data is the manifest.
        :raises SAMBrokerNotReadyError: If the broker has no name.
        :raises SAMBrokerNotFoundError: If the budget does not exist, or the user may not see it.
        :raises SAMBudgetBrokerError: If the manifest cannot be built.
        """
        command = SmarterJournalCliCommands(self.describe.__name__)
        if self.name is None:
            raise SAMBrokerNotReadyError(f"{self.kind} name property is not set.", thing=self.kind, command=command)
        if not self.budget or not self.is_visible_budget(self.budget):
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        try:
            data = self.django_orm_to_manifest_dict()
        except Exception as e:
            raise SAMBudgetBrokerError(
                f"Failed to describe {self.kind} {self.name}: {e}", thing=self.kind, command=command
            ) from e
        return self.json_response_ok(command=command, data=data)

    @classmethod
    def dependents(cls, instance: Budget) -> SAMDependents:
        """
        Return the resources that depend on a budget, of which there are none.

        A budget refers to the resources that it limits, and none refers to a budget, so it can always be deleted.

        :param instance: The budget.
        :returns: An empty list.
        """
        return []

    @classmethod
    def references(cls, instance: Budget) -> SAMDependents:
        """
        Return the resources that a budget uses, of which there are none.

        A budget limits the resources in its ``spec.resources``, but does not use them.

        :param instance: The budget.
        :returns: An empty list.
        """
        return []

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """
        Return brokers for the resources that depend on this budget, of which there are none.

        :returns: An empty list. See :meth:`dependents`.
        """
        return []

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the budget, which detaches it from its resources and removes the locks that block them.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :returns: The journaled response, whose data is empty.
        :raises SAMBrokerNotFoundError: If the budget does not exist, or the user may not see it.
        :raises SAMBudgetBrokerError: If the user is not a superuser, or the budget cannot be deleted.
        """
        command = SmarterJournalCliCommands(self.delete.__name__)
        if self.name is None or not self.budget or not self.is_visible_budget(self.budget):
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        if not self.is_superuser:
            raise SAMBudgetBrokerError(f"Only superusers may delete a {self.kind}.", thing=self.kind, command=command)
        self.verify_no_dependencies(command)
        try:
            self.budget.delete()
            self._budget = None
            self.cache_invalidations()
        except Exception as e:
            raise SAMBudgetBrokerError(
                f"Failed to delete {self.kind} {self.name}", thing=self.kind, command=command
            ) from e
        return self.json_response_ok(command=command, data={})

    def deploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Raise an exception, because a budget cannot be deployed.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.deploy.__name__)
        raise SAMBrokerNotImplementedError(
            message=f"{self.kind} {self.name} deploy() is not implemented.", thing=self.kind, command=command
        )

    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Raise an exception, because a budget cannot be undeployed.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError(
            message=f"{self.kind} {self.name} undeploy() is not implemented.", thing=self.kind, command=command
        )

    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return empty logs, because a budget has none.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :returns: The journaled response, whose logs are an empty string.
        """
        return self.json_response_logs()


__all__ = ["SAMBudgetBroker", "SAMBudgetBrokerError"]
