# pylint: disable=W0718
"""The broker of the Catalog kind, which runs the ``smarter`` cli's commands on Catalogs and their manifests."""

import datetime
from decimal import Decimal
from typing import List, Optional, Type

from django.db import transaction
from django.http import HttpRequest
from rest_framework.serializers import ModelSerializer

from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.llmtool.signals import broker_ready
from smarter.apps.backoffice.mcpclient.models import MCPClient
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.manifest.broker import (
    AbstractBroker,
    SAMDependency,
    SAMDependents,
    memoized_dependencies,
    rows_with_pk,
)
from smarter.apps.frontoffice.catalog.cart.lookups import row_fields_of
from smarter.apps.frontoffice.catalog.manifest.enum import SAMCatalogPricing
from smarter.apps.frontoffice.catalog.manifest.models.catalog.const import MANIFEST_KIND
from smarter.apps.frontoffice.catalog.manifest.models.catalog.metadata import (
    SAMCatalogMetadata,
)
from smarter.apps.frontoffice.catalog.manifest.models.catalog.model import SAMCatalog
from smarter.apps.frontoffice.catalog.manifest.models.catalog.spec import (
    SAMCatalogSpec,
    SAMCatalogSpecCategory,
    SAMCatalogSpecItem,
    SAMCatalogSpecModifierGroup,
    SAMCatalogSpecModifierOption,
    SAMCatalogSpecSource,
)
from smarter.apps.frontoffice.catalog.manifest.models.catalog.status import (
    SAMCatalogStatus,
    SAMCatalogStatusLoad,
)
from smarter.apps.frontoffice.catalog.models import Catalog
from smarter.apps.frontoffice.catalog.serializers import CatalogSerializer
from smarter.apps.frontoffice.catalog.sources import source_mcpclient, source_plugin
from smarter.apps.frontoffice.catalog.tasks.queue import queue_load_catalog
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

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.MANIFEST_LOGGING])

MAX_RESULTS = 1000
"""The most Catalogs that :meth:`SAMCatalogBroker.get` returns."""


class SAMCatalogBrokerError(SAMBrokerError):
    """Raised when a command on a Catalog fails, e.g. because the database refuses its row."""

    @property
    def get_formatted_err_message(self):
        """The heading of the error in the api's response."""
        return "Smarter API Catalog Manifest Broker Error"


class SAMCatalogBroker(AbstractBroker[Catalog, Catalog]):
    """
    Run the cli's commands on Catalogs, and convert between their manifests and their Django model.

    It implements ``apply``, ``describe``, ``get``, ``delete`` and ``example_manifest``. An LLMClient's order Interview
    sells from a Catalog, so ``prompt``, ``deploy`` and ``undeploy`` are refused, and ``logs`` returns no logs.
    """

    _manifest: Optional[SAMCatalog] = None
    _pydantic_model: Type[SAMCatalog] = SAMCatalog
    _catalog: Optional[Catalog] = None
    _name: Optional[str] = None
    _ready: bool = False

    def __init__(self, *args, **kwargs) -> None:
        """
        Initialize the broker from a manifest, or from the name of a Catalog, and log whether it is ready.

        :param args: Passed to :class:`~smarter.apps.core.manifest.broker.AbstractBroker`.
        :param kwargs: Passed to the base class, e.g. ``manifest`` or ``name``.
        """
        super().__init__(*args, **kwargs)
        logger.debug("broker for %s %s is %s.", self.kind, self.name, self.ready_state)

    @property
    def SerializerClass(self) -> Type[ModelSerializer]:
        """The serializer of a Catalog: :class:`~smarter.apps.frontoffice.catalog.serializers.CatalogSerializer`."""
        return CatalogSerializer

    @property
    def ready(self) -> bool:
        """
        Whether the broker can run a command: its base class is ready, and it has a manifest or an account.

        The first time that it is ready, it sends the ``broker_ready`` signal.
        """
        if self._ready:
            return self._ready
        if not super().ready:
            return False
        if self.manifest is not None or self.account is not None:
            self._ready = True
            self.send_broker_ready(broker_ready)
        return self._ready

    @property
    def catalog(self) -> Optional[Catalog]:
        """
        The user's Catalog of the broker's name, or None if there is none.

        It is read from the database once. Reading it never creates a Catalog: :meth:`apply` does that.
        """
        if self._catalog:
            return self._catalog
        if not self.user_profile or not self.name:
            return None
        self._catalog = Catalog.objects.filter(user_profile=self.user_profile, name=self.name).first()
        return self._catalog

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the manifest into the fields of a Catalog's row.

        ``categories``, ``modifierGroups`` and ``items`` are stored with their manifest names, and only with the fields
        that the manifest sets, so that :meth:`django_orm_to_manifest_dict` returns the manifest as it was written
        (:func:`~smarter.apps.frontoffice.catalog.cart.lookups.row_fields_of`). Prices are stored as decimal strings,
        which keep them exact.

        A manifest with a source sets only the source. The Catalog's contents stay as its last load left them. A
        manifest without a source clears the source, and the record of its loads.

        :returns: The values of the fields, by name, and the tags.
        :raises SAMBrokerNotReadyError: If the manifest is not loaded.
        """
        if not self.manifest:
            raise SAMBrokerNotReadyError(f"Manifest not loaded for {self.kind} broker.", thing=self.kind)
        spec = self.manifest.spec
        retval = {**super().manifest_to_django_orm()}
        if spec.source is not None:
            retval["source"] = spec.source.model_dump(mode="json", exclude_unset=True)
            return retval
        contents = row_fields_of(spec)
        retval.update(contents)
        retval["source"] = None
        retval["loaded_at"] = None
        retval["load_error"] = ""
        retval["next_load_at"] = None
        return retval

    def django_orm_to_manifest_dict(self) -> Optional[SmarterDictType]:
        """
        Convert the user's Catalog into its manifest, with its read-only ``status``.

        The manifest of a Catalog with a source contains the source, rather than the contents that were loaded from it,
        and its ``status.load`` says when it was last loaded, or why that failed.

        :returns: The manifest as a dict, or None if there is no such Catalog.
        :raises SAMBrokerNotReadyError: If the broker has no account or user profile.
        """
        if not self.account or not self.user_profile:
            raise SAMBrokerNotReadyError(
                f"Account and user profile are required to describe a {self.kind}.", thing=self.kind
            )
        catalog = self.catalog
        if not catalog:
            return None
        meta = SAMCatalogMetadata(
            name=catalog.name,
            description=catalog.description,
            version=catalog.version,
            tags=catalog.tags_list,
            annotations=catalog.annotations,
        )
        if catalog.source is None:
            spec = SAMCatalogSpec(
                sharing=catalog.sharing,  # type: ignore[arg-type]
                currency=catalog.currency,
                categories=catalog.categories,  # type: ignore[arg-type]
                modifierGroups=catalog.modifier_groups,  # type: ignore[arg-type]
                items=catalog.items,  # type: ignore[arg-type]
            )
            loaded = None
        else:
            # the contents come from the source: the manifest names it, and the status says what its loads did.
            spec = SAMCatalogSpec(
                sharing=catalog.sharing,  # type: ignore[arg-type]
                source=SAMCatalogSpecSource.model_validate(catalog.source),
            )
            loaded = SAMCatalogStatusLoad(
                loadedAt=catalog.loaded_at,
                error=catalog.load_error or None,
                nextLoadAt=catalog.next_load_at,
                items=len(catalog.item_list),
            )
        status = SAMCatalogStatus(
            accountNumber=required(self.account.account_number, "account.account_number"),
            username=self.user_profile.user.username,
            recordLocator=catalog.record_locator,
            created=required(catalog.created_at, "catalog.created_at"),
            modified=required(catalog.updated_at, "catalog.updated_at"),
            load=loaded,
        )
        model = SAMCatalog(apiVersion=self.api_version, kind=self.kind, metadata=meta, spec=spec, status=status)
        return model.model_dump()

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def formatted_class_name(self) -> str:
        """The name of the broker's class with the instance's id, formatted for log messages."""
        return self.formatted_text(f"{SAMCatalogBroker.__name__}[{id(self)}]")

    @property
    def kind(self) -> str:
        """The kind of the manifests that the broker accepts: ``Catalog``."""
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMCatalog]:
        """
        The Catalog's manifest as a Pydantic model, or None if the broker was created without one.

        :raises SAMCatalogBrokerError: If the manifest that it already loaded is of another kind.
        """
        if self._manifest:
            if not isinstance(self._manifest, SAMCatalog):
                raise SAMCatalogBrokerError("Cached manifest is not a SAMCatalog instance", thing=self.kind)
            return self._manifest
        if self.manifest_data is not None:
            self._manifest = SAMCatalog.model_validate(self.manifest_sections)
        return self._manifest

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    def cache_invalidations(self) -> None:
        """Remove the Catalog, and its owner's list of Catalogs, from the cache."""
        if self.catalog:
            Catalog.get_cached_object(pk=self.catalog.pk, invalidate=True)
        if self.user_profile:
            Catalog.get_cached_objects(user_profile=self.user_profile, invalidate=True)
        return super().cache_invalidations()

    ORMMetaModelClass = Catalog
    """The Django ORM model that holds the resource's name and owner: :class:`Catalog`."""

    @property
    def ORMModelClass(self) -> Type[Catalog]:
        """The Django model of a Catalog: :class:`~smarter.apps.frontoffice.catalog.models.Catalog`."""
        return Catalog

    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example Catalog manifest: a pizza shop's menu, with sizes, toppings, sides and drinks.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The manifest, in a journaled response.
        """
        command = SmarterJournalCliCommands(self.example_manifest.__name__)
        meta_data = SAMCatalogMetadata(
            name="example_catalog",
            description="A pizza shop's menu: pizzas in two sizes, toppings, a side and a drink.",
            version="1.0.0",
            tags=["example", "menu"],
            annotations={"smarter.sh/catalog/purpose": "example"},
        )
        categories = [
            SAMCatalogSpecCategory(id="pizzas", name="Pizzas"),
            SAMCatalogSpecCategory(id="sides", name="Sides"),
            SAMCatalogSpecCategory(id="drinks", name="Drinks"),
        ]
        size = SAMCatalogSpecModifierGroup(
            id="size",
            name="Size",
            pricing=SAMCatalogPricing.REPLACE.value,
            min=1,
            max=1,
            options=[
                SAMCatalogSpecModifierOption(id="medium", name="Medium", price=Decimal("12.00")),
                SAMCatalogSpecModifierOption(id="large", name="Large", price=Decimal("15.50")),
            ],
        )
        toppings = SAMCatalogSpecModifierGroup(
            id="toppings",
            name="Extra toppings",
            min=0,
            max=3,
            options=[
                SAMCatalogSpecModifierOption(id="mushrooms", name="Mushrooms", price=Decimal("1.25")),
                SAMCatalogSpecModifierOption(id="olives", name="Olives", price=Decimal("1.00")),
                SAMCatalogSpecModifierOption(id="pepperoni", name="Pepperoni", price=Decimal("1.75")),
            ],
        )
        items = [
            SAMCatalogSpecItem(
                id="margherita",
                name="Margherita",
                category="pizzas",
                description="Tomato, mozzarella and basil.",
                price=Decimal("12.00"),
                tags=["vegetarian"],
                modifierGroups=["size", "toppings"],
                removable=["basil"],
            ),
            SAMCatalogSpecItem(
                id="garlic_bread",
                name="Garlic bread",
                category="sides",
                price=Decimal("4.50"),
                tags=["vegetarian"],
            ),
            SAMCatalogSpecItem(id="cola", name="Cola", category="drinks", price=Decimal("2.00")),
        ]
        status = SAMCatalogStatus(
            accountNumber=required(
                smarter_cached_objects.smarter_account.account_number, "smarter_account.account_number"
            ),
            username=smarter_cached_objects.smarter_admin.username,
            recordLocator="abc123def456",
            created=datetime.datetime.now(),
            modified=datetime.datetime.now(),
        )
        model = SAMCatalog(
            apiVersion=self.api_version,
            kind=self.kind,
            metadata=meta_data,
            spec=SAMCatalogSpec(categories=categories, modifierGroups=[size, toppings], items=items),
            status=status,
        )
        return self.json_response_ok(command=command, data=model.model_dump())

    def get(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the Catalogs that the user may read, sorted by name.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The command's options: ``name`` returns only the Catalogs of that name, and an annotation
            selector only those that match it.
        :returns: At most :data:`MAX_RESULTS` Catalogs, and the titles of their columns.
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
        catalogs = Catalog.objects.with_read_permission_for(self.user_profile.user)  # type: ignore[attr-defined]
        if name:
            catalogs = catalogs.filter(name=name)
        catalogs = self.filter_by_annotation_selector(catalogs, kwargs)
        items = []
        for catalog in catalogs.order_by("name")[:MAX_RESULTS]:
            item = self.to_camel_case(CatalogSerializer(catalog).data)
            items.append(item)
        data = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMMetadataKeys.NAME.value: name,
            SAMKeys.METADATA.value: {"count": len(items)},
            SCLIResponseGet.KWARGS.value: kwargs,
            SCLIResponseGet.DATA.value: {
                SCLIResponseGetData.TITLES.value: self.get_model_titles(serializer=CatalogSerializer()),
                SCLIResponseGetData.ITEMS.value: items,
            },
        }
        return self.json_response_ok(command=command, data=data)

    def apply(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Create or update the user's Catalog from the manifest.

        A Catalog that the manifest doesn't change isn't saved again. The tags are set after the Catalog is saved,
        because they are rows of another table. If the manifest names a new or changed source, a load of the Catalog's
        contents is queued at once.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The result of the command.
        :raises SAMBrokerNotReadyError: If the broker has no manifest.
        :raises SAMCatalogBrokerError: If the Catalog can't be saved.
        """
        command = SmarterJournalCliCommands(self.apply.__name__)
        if not self.ready or not self.manifest:
            raise SAMBrokerNotReadyError(
                f"{self.kind} {self.name} broker is not ready", thing=self.kind, command=command
            )
        data = self.manifest_to_django_orm()
        tags = data.pop("tags", None) or []
        for field in ("id", "created_at", "updated_at"):
            data.pop(field, None)
        with transaction.atomic():
            catalog = self.catalog
            if catalog is None:
                catalog = Catalog(**data)
                changed = True
                source_changed = catalog.source is not None
            else:
                previous_source = catalog.source
                changed = bool(self.assign_changed_fields(catalog, data))
                source_changed = catalog.source is not None and catalog.source != previous_source
            changed = changed or self.tags_changed(catalog, tags)
            try:
                # an unchanged catalog is not saved again: see assign_changed_fields().
                if changed:
                    catalog.save()
                    catalog.tags.set(tags)
            except Exception as e:
                raise SAMCatalogBrokerError(
                    f"Failed to apply {self.kind} {self.manifest.metadata.name}: {e}", thing=self.kind, command=command
                ) from e
        self._catalog = catalog
        if changed:
            self.cache_invalidations()
        if source_changed:
            # a new or changed source is loaded at once, once the Catalog is committed, rather than at its next load.
            queue_load_catalog(catalog)
        return self.json_response_ok(command=command, data=self.command_result())

    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``prompt`` command: an LLMClient's Interview sells from a Catalog, which can't be prompted.

        :param request: Unused.
        :param args: Unused.
        :param kwargs: Unused.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="Prompt not implemented", thing=self.kind, command=command)

    def describe(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the manifest of a Catalog that the user may read, with its read-only ``status``.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The manifest, in a journaled response.
        :raises SAMBrokerNotReadyError: If the broker has no name.
        :raises SAMBrokerNotFoundError: If the user may read no Catalog of that name.
        :raises SAMCatalogBrokerError: If its row can't be converted into a manifest.
        """
        command = SmarterJournalCliCommands(self.describe.__name__)
        if self.name is None:
            raise SAMBrokerNotReadyError(f"{self.kind} name property is not set.", thing=self.kind, command=command)
        self._catalog = self.readable_by_name(Catalog, self.catalog)  # type: ignore[assignment]
        if not self._catalog:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        try:
            data = self.django_orm_to_manifest_dict()
        except Exception as e:
            raise SAMCatalogBrokerError(
                f"Failed to describe {self.kind} {self.name}: {e}", thing=self.kind, command=command
            ) from e
        return self.json_response_ok(command=command, data=data)

    @classmethod
    def dependents(cls, instance: Catalog) -> SAMDependents:
        """
        Return the resources that use a Catalog: the order Interviews whose ``order.catalog`` names it.

        :param instance: The Catalog.
        :returns: The kind Interview, with the queryset of the Interviews.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.sam.kinds import SAMKinds
        from smarter.apps.frontoffice.interview.models import Interview

        return [(SAMKinds.INTERVIEW.value, Interview.objects.filter(catalog=instance))]

    @classmethod
    def references(cls, instance: Catalog) -> SAMDependents:
        """
        Return the resources that a Catalog uses: the plugin or the MCPClient that its ``spec.source`` names.

        :param instance: The Catalog.
        :returns: Two pairs of a kind and a queryset: the plugin, whose kind is None because each plugin has its own,
            and the MCPClient. At most one of the querysets has a row.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.sam.kinds import SAMKinds

        plugin = source_plugin(instance)
        mcpclient = source_mcpclient(instance)
        return [
            (None, rows_with_pk(PluginMeta.objects, plugin.pk if plugin else None)),
            (SAMKinds.MCP_CLIENT.value, rows_with_pk(MCPClient.objects, mcpclient.pk if mcpclient else None)),
        ]

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """
        Return the resources that use this Catalog, which ``describe`` reports, and which prevent its deletion.

        :returns: One for each resource of :meth:`dependents`.
        """
        return self.dependency_brokers_for(self.catalog)

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the user's Catalog.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: An empty result.
        :raises SAMBrokerNotFoundError: If the user has no Catalog of that name.
        :raises SAMBrokerDependenciesError: If an Interview uses the Catalog.
        :raises SAMCatalogBrokerError: If the database refuses to delete it.
        """
        command = SmarterJournalCliCommands(self.delete.__name__)
        if self.name is None or not self.catalog:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        self.verify_no_dependencies(command)
        try:
            self.cache_invalidations()
            self.catalog.delete()
            self._catalog = None
        except Exception as e:
            raise SAMCatalogBrokerError(
                f"Failed to delete {self.kind} {self.name}", thing=self.kind, command=command
            ) from e
        return self.json_response_ok(command=command, data={})

    def deploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``deploy`` command: an order uses a Catalog as soon as it is applied.

        :param request: Unused.
        :param args: Unused.
        :param kwargs: Unused.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.deploy.__name__)
        raise SAMBrokerNotImplementedError(
            message=f"{self.kind} {self.name} deploy() is not implemented.", thing=self.kind, command=command
        )

    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``undeploy`` command: a Catalog isn't deployed on its own.

        :param request: Unused.
        :param args: Unused.
        :param kwargs: Unused.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError(
            message=f"{self.kind} {self.name} undeploy() is not implemented.", thing=self.kind, command=command
        )

    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an empty ``logs`` response: Smarter keeps no log for each Catalog.

        :param request: Unused.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The response, without logs.
        """
        return self.json_response_logs()
