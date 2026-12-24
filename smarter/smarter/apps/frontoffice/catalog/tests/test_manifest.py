"""Test the Catalog manifest's spec: what it accepts, and the errors that it gives for what it refuses."""

from decimal import Decimal

from pydantic import ValidationError

from smarter.apps.frontoffice.catalog.manifest.models.catalog.spec import (
    SAMCatalogSpec,
    duplicate_ids,
)
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase


def size_group(**fields: object) -> SmarterDictType:
    """A modifier group that sets the price: a size, medium or large."""
    group: SmarterDictType = {
        "id": "size",
        "name": "Size",
        "pricing": "replace",
        "min": 1,
        "max": 1,
        "options": [{"id": "medium", "name": "Medium", "price": 12}, {"id": "large", "name": "Large", "price": 15}],
    }
    group.update(fields)
    return group


def spec_of(**fields: object) -> SAMCatalogSpec:
    """A spec of one pizza with a size, changed by the fields given."""
    spec: SmarterDictType = {
        "categories": [{"id": "pizzas", "name": "Pizzas"}],
        "modifierGroups": [size_group()],
        "items": [
            {"id": "margherita", "name": "Margherita", "category": "pizzas", "price": 12, "modifierGroups": ["size"]}
        ],
    }
    spec.update(fields)
    return SAMCatalogSpec(**spec)


class TestCatalogSpec(SmarterTestBase):
    """Test the Catalog spec's validation."""

    def test_a_valid_spec(self):
        spec = spec_of()
        self.assertEqual(spec.currency, "USD")
        self.assertEqual(spec.items[0].price, Decimal("12"))
        self.assertEqual((spec.items[0].maxQuantity, spec.items[0].available), (20, True))
        self.assertEqual(spec.modifierGroups[0].options[0].price, Decimal("12"))

    def test_prices_are_exact(self):
        """A price written as 0.1 stays 0.1, and a price with more than 4 decimals or below 0 is refused."""
        spec = spec_of(items=[{"id": "cola", "name": "Cola", "price": "0.10"}])
        self.assertEqual(spec.items[0].price * 3, Decimal("0.30"))
        for price in ("0.12345", "-1"):
            with self.subTest(price=price), self.assertRaises(ValidationError):
                spec_of(items=[{"id": "cola", "name": "Cola", "price": price}])

    def test_refused(self):
        """Each mistake is refused, with a message that says what to correct."""
        pizza = {"id": "margherita", "name": "Margherita", "price": 12}
        for fields, error in (
            ({"items": [{**pizza, "category": "salads"}]}, "there is no category salads"),
            ({"items": [{**pizza, "modifierGroups": ["crust"]}]}, "there is no modifier group crust"),
            ({"items": [{**pizza, "modifierGroups": ["size", "size"]}]}, "repeat: size"),
            ({"items": [pizza, pizza]}, "items: each id must be unique"),
            ({"categories": [{"id": "a", "name": "A"}, {"id": "a", "name": "B"}]}, "categories: each id"),
            ({"modifierGroups": [size_group(), size_group()]}, "modifierGroups: each id"),
            ({"modifierGroups": [size_group(min=0)]}, "takes exactly one pick"),
            ({"modifierGroups": [size_group(pricing="add", min=2, max=1)]}, "min \\(2\\) is more than max"),
            ({"modifierGroups": [size_group(pricing="add", max=3)]}, "max \\(3\\) is more than its 2 options"),
            (
                {
                    "modifierGroups": [size_group(), size_group(id="crust")],
                    "items": [{**pizza, "modifierGroups": ["size", "crust"]}],
                },
                "only one of its groups may set its price",
            ),
        ):
            with self.subTest(error=error), self.assertRaisesRegex((SAMValidationError, ValidationError), error):
                spec_of(**fields)

    def test_refused_fields(self):
        """An unknown field, a bad id or currency, and an empty list of items are refused."""
        refused: list[SmarterDictType] = [
            {"items": [{"id": "cola", "name": "Cola", "price": 2, "cost": 1}]},
            {"items": [{"id": "Cola!", "name": "Cola", "price": 2}]},
            {"items": []},
            {"currency": "usd"},
        ]
        for fields in refused:
            with self.subTest(fields=fields), self.assertRaises((SAMValidationError, ValidationError)):
                spec_of(**fields)

    def test_a_source(self):
        """A spec may name a source instead of its contents, which then come from it: a url, a Plugin or a tool."""
        cases: list[SmarterDictType] = [
            {"url": "https://example.com/menu.json"},
            {"plugin": "menu_query", "arguments": {"shop": 1}},
            {"mcpClient": "pos", "tool": "get_menu", "refreshMinutes": 5},
        ]
        for source in cases:
            with self.subTest(source=source):
                spec = SAMCatalogSpec(source=source)  # type: ignore[arg-type]
                self.assertIsNotNone(spec.source)
                self.assertEqual(spec.items, [])
        spec = SAMCatalogSpec(source={"url": "https://example.com/menu.json"})  # type: ignore[arg-type]
        assert spec.source is not None
        self.assertEqual(spec.source.refreshMinutes, 60)

    def test_a_source_refused(self):
        """Each mistake in a source is refused, with a message that says what to correct."""
        url = "https://example.com/menu.json"
        for source, error in (
            ({}, "set exactly one of url, plugin and mcpClient"),
            ({"url": url, "plugin": "menu_query"}, "set exactly one of url, plugin and mcpClient"),
            ({"mcpClient": "pos"}, "names the tool to call"),
            ({"plugin": "menu_query", "tool": "get_menu"}, "only an MCPClient source names a tool"),
            ({"url": url, "arguments": {"shop": 1}}, "a url source takes no arguments"),
            ({"url": "http://example.com/menu.json"}, "should match pattern"),
            ({"url": url, "refreshMinutes": 1}, "greater than or equal to 5"),
            ({"url": url, "headers": {}}, "Extra inputs are not permitted"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex((SAMValidationError, ValidationError), error):
                SAMCatalogSpec(source=source)  # type: ignore[arg-type]

    def test_a_source_and_contents_refused(self):
        """A spec with a source lists no contents of its own: they come from the source."""
        with self.assertRaisesRegex(SAMValidationError, "never from its manifest"):
            spec_of(source={"url": "https://example.com/menu.json"})

    def test_duplicate_ids(self):
        self.assertEqual(duplicate_ids(["a", "b", "a", "a", "c", "b"]), ["a", "b"])
        self.assertEqual(duplicate_ids([]), [])
