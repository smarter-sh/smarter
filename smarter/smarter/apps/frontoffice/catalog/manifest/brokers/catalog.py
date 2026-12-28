# pylint: disable=W0718
"""The broker of the kind Catalog, which applies and describes its manifests."""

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


class SAMCatalogBrokerError(SAMBrokerError):
    """Base exception for Smarter API Catalog Broker handling."""

    @property
    def get_formatted_err_message(self):
        """The heading of this error's message."""
        return "Smarter API Catalog Manifest Broker Error"


class SAMCatalogBroker(AbstractBroker[Catalog, Catalog]):
    """
    Broker for :py:class:`SAM <smarter.apps.core.manifest.models.AbstractSAMMetadataBase>` Catalog manifests.

    The broker converts between Catalog manifests and the :class:`~smarter.apps.frontoffice.catalog.models.Catalog` Django ORM
    model, and implements the ``smarter`` CLI commands for Catalogs: ``apply``, ``describe``, ``get``, ``delete`` and
    ``example_manifest``. Catalogs are not deployed, so ``deploy`` and ``undeploy`` are not implemented.
    """

    _manifest: Optional[SAMCatalog] = None
    _pydantic_model: Type[SAMCatalog] = SAMCatalog
    _catalog: Optional[Catalog] = None
    _name: Optional[str] = None
    _ready: bool = False

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        logger.debug("broker for %s %s is %s.", self.kind, self.name, self.ready_state)

    @property
    def SerializerClass(self) -> Type[ModelSerializer]:
        """The Django ORM model serializer class for the Catalog."""
        return CatalogSerializer

    @property
    def ready(self) -> bool:
        """A broker is ready if it has a manifest, or an account."""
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
        """The user's Catalog with the broker's name, if it exists.

        It is never created here: :meth:`apply` does that.
        """
        if self._catalog:
            return self._catalog
        if not self.user_profile or not self.name:
            return None
        self._catalog = Catalog.objects.filter(user_profile=self.user_profile, name=self.name).first()
        return self._catalog

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the manifest into a dict of Django ORM Catalog fields.

        ``categories``, ``modifierGroups`` and ``items`` are stored with their manifest names, and only with the
        fields that the manifest sets, so that :meth:`django_orm_to_manifest_dict` returns the manifest as it was
        written (:func:`~smarter.apps.frontoffice.catalog.cart.lookups.row_fields_of`). Prices are stored as decimal
        strings, which keep them exact.

        A manifest with a source sets only the source: the contents are what its last load read, which applying the
        manifest again leaves as they are. A manifest without one clears the source, and what its loads recorded.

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
        """Convert the Catalog into a manifest dict, with its status."""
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
        """The class name, for logging."""
        return self.formatted_text(f"{SAMCatalogBroker.__name__}[{id(self)}]")

    @property
    def kind(self) -> str:
        """The manifest kind: Catalog."""
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMCatalog]:
        """The Catalog manifest, as a Pydantic model, from the client's manifest data."""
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
        """Invalidate the cached Catalog, and the user's cached Catalog lists."""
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
        """Return an example Catalog manifest: a pizza shop's menu, with sizes, toppings, sides and drinks."""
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
        """Return the Catalogs that the user may read, optionally filtered by name."""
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
        Create or update the Catalog from the manifest.

        .. note::

            tags are handled separately because they are of type TaggableManager and
            require a different method to set them.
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
        Refuse the ``prompt`` command: Catalogs cannot be prompted.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :raises SAMBrokerNotImplementedError: always.
        """
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="Prompt not implemented", thing=self.kind, command=command)

    def describe(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """Return the Catalog as a manifest, with its status."""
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
        """Return the resources that use a Catalog: the order Interviews whose ``order.catalog`` names it (ADR-039).

        :param instance: The Catalog.
        :type instance: Catalog
        :return: The Interviews.
        :rtype: SAMDependents
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.sam.kinds import SAMKinds
        from smarter.apps.frontoffice.interview.models import Interview

        return [(SAMKinds.INTERVIEW.value, Interview.objects.filter(catalog=instance))]

    @classmethod
    def references(cls, instance: Catalog) -> SAMDependents:
        """Return the resources that a Catalog uses: the plugin or the MCPClient that its ``spec.source`` names.

        :param instance: The Catalog.
        :type instance: Catalog
        :return: The plugin, which has its own kind, and the MCPClient. A Catalog has at most one of them.
        :rtype: SAMDependents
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
        """Return brokers for the resources that use this Catalog.

        :return: A broker for each of :meth:`dependents`.
        :rtype: List[SAMDependency]
        """
        return self.dependency_brokers_for(self.catalog)

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """Delete the Catalog.

        Refused while other resources use it.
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
        Refuse the ``deploy`` command: Catalogs are not deployed.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :raises SAMBrokerNotImplementedError: always.
        """
        command = SmarterJournalCliCommands(self.deploy.__name__)
        raise SAMBrokerNotImplementedError(
            message=f"{self.kind} {self.name} deploy() is not implemented.", thing=self.kind, command=command
        )

    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``undeploy`` command: Catalogs are not deployed.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :raises SAMBrokerNotImplementedError: always.
        """
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError(
            message=f"{self.kind} {self.name} undeploy() is not implemented.", thing=self.kind, command=command
        )

    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return a ``logs`` response whose logs are empty: Catalogs have no logs.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: An ok response with empty logs.
        """
        return self.json_response_logs()
