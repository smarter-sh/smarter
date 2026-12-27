# pylint: disable=wrong-import-position
"""Test SAMCatalogBroker."""

import os
from decimal import Decimal
from unittest.mock import patch

from smarter.apps.core.manifest.tests.test_broker_base import TestSAMBrokerBaseClass
from smarter.apps.frontoffice.catalog.manifest.brokers.catalog import SAMCatalogBroker
from smarter.apps.frontoffice.catalog.manifest.models.catalog.model import SAMCatalog
from smarter.apps.frontoffice.catalog.models import Catalog
from smarter.apps.frontoffice.catalog.tests.base_classes import (
    TestCatalogQueuedTasksMixin,
)
from smarter.apps.frontoffice.interview.models import Interview
from smarter.apps.frontoffice.interview.tests.helpers import interview_of
from smarter.lib import json, logging
from smarter.lib.manifest.broker import (
    SAMBrokerDependenciesError,
    SAMBrokerError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
)
from smarter.lib.manifest.parsing import parse_manifest

logger = logging.getSmarterLogger(__name__)

CATALOG_NAME = "test_catalog"


SOURCE_SPEC = """spec:
  source:
    url: https://example.com/menu.json
    refreshMinutes: 30
"""
"""The spec of the test manifest with a source instead of its contents."""


class TestSmarterCatalogBroker(TestSAMBrokerBaseClass, TestCatalogQueuedTasksMixin):
    """Test the Smarter SAMCatalogBroker."""

    @classmethod
    def tearDownClass(cls):
        Catalog.objects.filter(user_profile__account=cls.account).delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = self.get_data_full_filepath("catalog.yaml")
        self.addCleanup(Catalog.objects.filter(user_profile=self.user_profile).delete)

    @property
    def SAMBrokerClass(self) -> type[SAMCatalogBroker]:
        return SAMCatalogBroker

    @property
    def broker(self) -> SAMCatalogBroker:
        return super().broker  # type: ignore[return-value]

    def manifest_text(self) -> str:
        """Return the text of the test manifest."""
        with open(self.get_data_full_filepath("catalog.yaml"), encoding="utf-8") as f:
            return f.read()

    def broker_for(self, manifest: str) -> SAMCatalogBroker:
        """Return a broker for a manifest's text."""
        return SAMCatalogBroker(request=self.request, manifest=parse_manifest(manifest))

    def catalog(self) -> Catalog:
        """Return the user's Catalog."""
        return Catalog.objects.get(user_profile=self.user_profile, name=CATALOG_NAME)

    def test_broker_initialization(self):
        """Test the broker's kind and model classes, and that it creates nothing lazily."""
        self.assertTrue(self.ready)
        self.assertEqual(self.broker.kind, "Catalog")
        self.assertIs(self.broker.ORMModelClass, Catalog)
        self.assertIs(self.broker.ORMMetaModelClass, Catalog)
        self.assertIsInstance(self.broker.manifest, SAMCatalog)
        self.assertIsNone(self.broker.catalog)

    def test_example_manifest(self):
        """Test that example_manifest() returns a valid Catalog, whose prices survive JSON exactly."""
        response = self.broker.example_manifest(self.request)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        manifest = SAMCatalog(**json.loads(response.content)["data"])
        self.assertEqual([item.id for item in manifest.spec.items], ["margherita", "garlic_bread", "cola"])
        self.assertEqual(manifest.spec.modifierGroups[0].options[1].price, Decimal("15.50"))

    def test_apply(self):
        """Test that apply() creates the Catalog, with prices as exact decimal strings, and only the fields set."""
        response = self.broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        catalog = self.catalog()
        self.assertEqual(catalog.currency, "CAD")
        self.assertEqual([category["id"] for category in catalog.categories], ["pizzas", "drinks"])
        self.assertEqual(
            catalog.items[1], {"id": "cola", "name": "Cola", "category": "drinks", "price": "2", "maxQuantity": 6}
        )
        size = catalog.modifier_groups[0]
        self.assertEqual([option["price"] for option in size["options"]], ["12.0", "15.50"])
        self.assertFalse(catalog.modifier_groups[1]["options"][1]["available"])
        self.assertEqual(len(catalog.item_list), 2)
        self.assertEqual(sorted(catalog.tags_list), ["test"])

    def test_apply_refuses_a_missing_group(self):
        """Test that apply() refuses an item that names a modifier group that doesn't exist, and creates nothing."""
        manifest = self.manifest_text().replace("modifierGroups: [size, toppings]", "modifierGroups: [size, crust]")
        with self.assertRaisesRegex(Exception, "there is no modifier group crust"):
            self.broker_for(manifest).apply(self.request, **self.kwargs)
        self.assertFalse(Catalog.objects.filter(user_profile=self.user_profile, name=CATALOG_NAME).exists())

    def test_apply_unchanged_does_not_save(self):
        """Applying an unchanged manifest again leaves the row, its updated_at and its caches alone."""
        self.broker.apply(self.request, **self.kwargs)
        updated_at = self.catalog().updated_at
        broker = self.broker_for(self.manifest_text())
        with (
            patch.object(Catalog, "save", autospec=True) as save,
            patch.object(SAMCatalogBroker, "cache_invalidations") as cache_invalidations,
        ):
            response = broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        save.assert_not_called()
        cache_invalidations.assert_not_called()
        self.assertEqual(self.catalog().updated_at, updated_at)

    def test_apply_changed_saves(self):
        """A changed price is saved, on the same row."""
        self.broker.apply(self.request, **self.kwargs)
        pk = self.catalog().pk
        manifest = self.manifest_text().replace("price: 1.75", "price: 2.25")
        self.broker_for(manifest).apply(self.request, **self.kwargs)
        self.assertEqual(self.catalog().pk, pk)
        self.assertEqual(self.catalog().modifier_groups[1]["options"][2]["price"], "2.25")

    def test_describe(self):
        """Test that describe() round trips the manifest, with the sharing that apply chose."""
        self.broker.apply(self.request, **self.kwargs)
        response = self.broker_for(self.manifest_text()).describe(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        data = json.loads(response.content)["data"]
        described = SAMCatalog(**data)
        applied = self.broker_for(self.manifest_text()).manifest
        assert applied is not None
        self.assertEqual(described.spec.sharing, "private")
        self.assertEqual(described.spec.model_dump(exclude={"sharing"}), applied.spec.model_dump(exclude={"sharing"}))
        self.assertEqual(data["status"]["dependencies"], [])

    def test_describe_not_found(self):
        """Test that describe() fails for a Catalog that does not exist."""
        with self.assertRaises(SAMBrokerNotFoundError):
            self.broker.describe(self.request, **self.kwargs)

    def test_get(self):
        """Test that get() lists the user's Catalogs, with their item counts, and filters by name."""
        self.broker.apply(self.request, **self.kwargs)
        response = self.broker.get(self.request)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        items = json.loads(response.content)["data"]["data"]["items"]
        catalogs = {item["name"]: item for item in items}
        self.assertEqual(catalogs[CATALOG_NAME]["itemCount"], 2)
        response = self.broker.get(self.request, name="no_such_catalog")
        self.assertEqual(json.loads(response.content)["data"]["data"]["items"], [])

    def test_delete(self):
        """Test that delete() deletes the Catalog, and that nothing depends on it yet."""
        self.broker.apply(self.request, **self.kwargs)
        catalog = self.catalog()
        self.assertFalse(SAMCatalogBroker.has_dependents(catalog))
        # this Catalog's items are in its manifest, so it is loaded from no Plugin and no MCPClient.
        for _, rows in SAMCatalogBroker.references(catalog):
            self.assertEqual(list(rows), [])
        self.assertEqual(self.broker_for(self.manifest_text()).dependencies(), [])
        response = self.broker_for(self.manifest_text()).delete(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.assertFalse(Catalog.objects.filter(user_profile=self.user_profile, name=CATALOG_NAME).exists())
        with self.assertRaises(SAMBrokerNotFoundError):
            self.broker_for(self.manifest_text()).delete(self.request, **self.kwargs)

    def test_an_order_depends_on_it(self):
        """Test that an order Interview whose items come from the Catalog depends on it, and keeps it from deletion."""
        self.broker.apply(self.request, **self.kwargs)
        catalog = self.catalog()
        interview = interview_of("cart_order.yaml")
        interview.name = f"test_catalog_broker_{self.hash_suffix}"
        interview.user_profile = self.user_profile
        interview.catalog = catalog
        interview.save()
        # the Interview is deleted before the Catalog, which it protects.
        self.addCleanup(Interview.objects.filter(pk=interview.pk).delete)
        self.assertTrue(SAMCatalogBroker.has_dependents(catalog))
        dependents = [(kind, list(rows)) for kind, rows in SAMCatalogBroker.dependents(catalog)]
        self.assertEqual(dependents, [("Interview", [interview])])
        with self.assertRaises(SAMBrokerDependenciesError):
            self.broker_for(self.manifest_text()).delete(self.request, **self.kwargs)

    def source_manifest(self, refresh_minutes: int = 30) -> str:
        """Return the test manifest, with a source instead of its contents."""
        text = self.manifest_text()
        head = text[: text.index("spec:")]
        spec = SOURCE_SPEC.replace("refreshMinutes: 30", f"refreshMinutes: {refresh_minutes}")
        return head + spec

    def test_apply_a_source(self):
        """Test that apply() stores a source, queues its first load, and doesn't load again for an unchanged one."""
        self.broker_for(self.source_manifest()).apply(self.request, **self.kwargs)
        catalog = self.catalog()
        self.assertEqual(catalog.source, {"url": "https://example.com/menu.json", "refreshMinutes": 30})
        self.assertEqual(catalog.items, [])
        self.assertFalse(catalog.is_loaded)
        self.catalog_tasks["load_catalog_task"].delay.assert_called_once_with(catalog.pk)
        # a load fills in the contents, which applying the same manifest again leaves as they are.
        Catalog.objects.filter(pk=catalog.pk).update(items=[{"id": "cola", "name": "Cola", "price": "2.00"}])
        self.forget_catalog_tasks()
        self.broker_for(self.source_manifest()).apply(self.request, **self.kwargs)
        self.assertEqual(self.catalog().items, [{"id": "cola", "name": "Cola", "price": "2.00"}])
        self.catalog_tasks["load_catalog_task"].delay.assert_not_called()
        # a changed source is loaded again at once.
        self.broker_for(self.source_manifest(refresh_minutes=15)).apply(self.request, **self.kwargs)
        self.catalog_tasks["load_catalog_task"].delay.assert_called_once_with(catalog.pk)

    def test_apply_contents_after_a_source(self):
        """Test that a manifest that lists its contents again clears the source, and what its loads recorded."""
        self.broker_for(self.source_manifest()).apply(self.request, **self.kwargs)
        Catalog.objects.filter(pk=self.catalog().pk).update(load_error="unreachable")
        self.forget_catalog_tasks()
        self.broker_for(self.manifest_text()).apply(self.request, **self.kwargs)
        catalog = self.catalog()
        self.assertIsNone(catalog.source)
        self.assertEqual(catalog.load_error, "")
        self.assertEqual(len(catalog.items), 2)
        self.catalog_tasks["load_catalog_task"].delay.assert_not_called()

    def test_describe_a_source(self):
        """Test that describe() returns the source, without contents, and what its loads did in the status."""
        self.broker_for(self.source_manifest()).apply(self.request, **self.kwargs)
        Catalog.objects.filter(pk=self.catalog().pk).update(load_error="The source url could not be read.")
        response = self.broker_for(self.source_manifest()).describe(self.request, **self.kwargs)
        data = json.loads(response.content)["data"]
        described = SAMCatalog(**data)
        assert described.spec.source is not None
        self.assertEqual(described.spec.source.url, "https://example.com/menu.json")
        self.assertEqual(described.spec.items, [])
        load = data["status"]["load"]
        self.assertEqual(load["error"], "The source url could not be read.")
        self.assertEqual(load["items"], 0)
        self.assertIsNone(load["loadedAt"])

    def test_not_implemented(self):
        """Test that deploy, undeploy and prompt are not implemented, and that logs are empty."""
        for method in (self.broker.deploy, self.broker.undeploy, self.broker.prompt):
            with (
                self.subTest(method=method.__name__),
                self.assertRaises((SAMBrokerNotImplementedError, SAMBrokerError)),
            ):
                method(self.request, **self.kwargs)
        response = self.broker.logs(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
