"""Test :mod:`smarter.apps.frontoffice.catalog.sources`: loading a Catalog's contents from the operator's systems."""

import json
from unittest.mock import MagicMock, patch

from pydantic import JsonValue

from smarter.apps.backoffice.llmtool.plugin import safe_http
from smarter.apps.backoffice.mcpclient.connection import MCPToolResult
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.catalog import sources
from smarter.apps.frontoffice.catalog.cart.lookups import (
    CatalogNotLoadedError,
    row_fields_of,
    spec_of,
)
from smarter.apps.frontoffice.catalog.manifest.models.catalog.spec import (
    SAMCatalogSpecSource,
)
from smarter.apps.frontoffice.catalog.models import Catalog
from smarter.apps.frontoffice.catalog.sources import (
    CatalogSourceError,
    contents_of,
    load_catalog,
    parse_text,
    unwrap,
)
from smarter.apps.frontoffice.catalog.tests.base_classes import (
    TestCatalogQueuedTasksMixin,
)
from smarter.apps.frontoffice.catalog.tests.helpers import catalog_of, manifest_spec
from smarter.lib.typing import SmarterDictType

URL = "https://example.com/menu.json"


def contents() -> SmarterDictType:
    """The test manifest's contents, as a source returns them: the spec's fields, without sharing."""
    spec = manifest_spec()
    retval = spec.model_dump(mode="json", include={"currency", "categories", "modifierGroups", "items"})
    return retval


def response_of(text: str, content_type: str = "application/json") -> safe_http.SafeResponse:
    """A url's response, with a body."""
    response = safe_http.SafeResponse(
        url=URL, status_code=200, headers={"content-type": content_type}, content=text.encode("utf-8")
    )
    return response


class TestCatalogSourceContents(TestAccountMixin):
    """Test reading what a source returned as a Catalog's contents."""

    def test_parse_text(self):
        """JSON and YAML are both read, and anything else is refused."""
        self.assertEqual(parse_text('{"currency": "EUR"}'), {"currency": "EUR"})
        self.assertEqual(parse_text("currency: EUR\n"), {"currency": "EUR"})
        with self.assertRaises(CatalogSourceError):
            parse_text("currency: [EUR\n")

    def test_unwrap(self):
        """Text is parsed, and a SQL result of one row with one column is that column's value."""
        menu = contents()
        self.assertEqual(unwrap(json.dumps(menu)), menu)
        self.assertEqual(unwrap([{"menu_json": json.dumps(menu)}]), menu)
        self.assertEqual(unwrap([{"menu_json": menu}]), menu)
        two_rows: JsonValue = [{"a": 1}, {"a": 2}]
        self.assertEqual(unwrap(two_rows), two_rows)

    def test_contents_of(self):
        """Valid contents become a spec, with decimal prices."""
        spec = contents_of(contents())
        self.assertEqual(spec.currency, "CAD")
        self.assertEqual(len(spec.items), len(manifest_spec().items))
        self.assertIsNone(spec.source)

    def test_contents_of_refuses(self):
        """A list, a field other than the contents', and invalid contents are each refused, with why."""
        menu = contents()
        no_items = dict(menu, items=[])
        cases: dict[str, JsonValue] = {
            "a list": [1, 2],
            "a source": dict(menu, source={"url": URL}),
            "sharing": dict(menu, sharing={}),
            "no items": no_items,
        }
        for name, value in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(CatalogSourceError):
                    contents_of(value)


class TestCatalogSources(TestAccountMixin, TestCatalogQueuedTasksMixin):
    """Test reading each kind of source, and recording a load in the Catalog."""

    def new_catalog(self, name: str, source: SmarterDictType) -> Catalog:
        """Save a Catalog of the user's with a source, its contents empty until it is loaded."""
        catalog = Catalog(name=name, user_profile=self.user_profile, source=source)
        catalog.save()
        self.addCleanup(catalog.delete)
        return catalog

    def test_url(self):
        """A url's JSON body is the contents, read through the guarded http client."""
        catalog = self.new_catalog("test_catalog_source_url", {"url": URL})
        with patch.object(sources.safe_http, "fetch", return_value=response_of(json.dumps(contents()))) as fetch:
            self.assertTrue(load_catalog(catalog))
        self.assertEqual(fetch.call_args.args[0], URL)
        catalog.refresh_from_db()
        self.assertEqual(catalog.items, row_fields_of(contents_of(contents()))["items"])
        self.assertEqual(catalog.currency, "CAD")
        self.assertIsNotNone(catalog.loaded_at)
        self.assertIsNotNone(catalog.next_load_at)
        self.assertEqual(catalog.load_error, "")
        self.assertEqual(len(spec_of(catalog).items), len(catalog.items))

    def test_url_failures(self):
        """A url that can't be read, or whose body isn't text, is a CatalogSourceError, with why."""
        cases = {
            "refused": safe_http.SafeHttpError("not permitted"),
            "not text": safe_http.SafeResponse(url=URL, status_code=200, headers={}, content=b"\xff\xfe\xfa"),
        }
        for name, outcome in cases.items():
            with self.subTest(case=name):
                if isinstance(outcome, Exception):
                    fetch = MagicMock(side_effect=outcome)
                else:
                    fetch = MagicMock(return_value=outcome)
                with patch.object(sources.safe_http, "fetch", fetch):
                    with self.assertRaises(CatalogSourceError):
                        sources.fetch_url(URL)

    def test_plugin(self):
        """A Plugin is found by name in the owner's scopes, and called with the source's arguments."""
        catalog = self.new_catalog("test_catalog_source_plugin", {"plugin": "menu_query", "arguments": {"shop": 1}})
        plugin = MagicMock()
        plugin.tool_call_fetch_plugin_response.return_value = json.dumps([{"menu_json": contents()}])
        plugin_meta = MagicMock()
        with (
            patch.object(sources, "resolve_by_name_or_none", return_value=plugin_meta) as resolve,
            patch.object(sources.Plugins, "load_plugin", return_value=plugin) as load_plugin,
        ):
            self.assertTrue(load_catalog(catalog))
        self.assertEqual(resolve.call_args.args[1], "menu_query")
        load_plugin.assert_called_once_with(plugin_meta, catalog.user_profile)
        plugin.tool_call_fetch_plugin_response.assert_called_once_with({"shop": 1})

    def test_plugin_failures(self):
        """A Plugin that the owner can't use, or that can't be loaded, is a CatalogSourceError."""
        catalog = self.new_catalog("test_catalog_source_no_plugin", {"plugin": "menu_query"})
        source = SAMCatalogSpecSource.model_validate(catalog.source)
        with patch.object(sources, "resolve_by_name_or_none", return_value=None):
            with self.assertRaises(CatalogSourceError):
                sources.call_plugin(catalog, source)
        with (
            patch.object(sources, "resolve_by_name_or_none", return_value=MagicMock()),
            patch.object(sources.Plugins, "load_plugin", return_value=None),
        ):
            with self.assertRaises(CatalogSourceError):
                sources.call_plugin(catalog, source)

    def test_mcp_tool(self):
        """An MCPClient's tool is called through the tool runner, and its text is the contents."""
        source = {"mcpClient": "pos", "tool": "get_menu", "arguments": {"store": "main"}}
        catalog = self.new_catalog("test_catalog_source_mcp", source)
        mcpclient = MagicMock()
        result = MCPToolResult(text=json.dumps(contents()))
        with (
            patch.object(sources, "resolve_by_name_or_none", return_value=mcpclient),
            patch.object(sources, "MCPServerConnection") as connection,
            patch.object(sources, "call_tool", return_value=result) as call_tool,
        ):
            self.assertTrue(load_catalog(catalog))
        connection.assert_called_once_with(mcpclient)
        call_tool.assert_called_once_with(connection.return_value, "get_menu", {"store": "main"})

    def test_mcp_tool_failures(self):
        """An MCPClient that the owner can't use, or a tool that reports an error, is a CatalogSourceError."""
        catalog = self.new_catalog("test_catalog_source_mcp_error", {"mcpClient": "pos", "tool": "get_menu"})
        source = SAMCatalogSpecSource.model_validate(catalog.source)
        with patch.object(sources, "resolve_by_name_or_none", return_value=None):
            with self.assertRaises(CatalogSourceError):
                sources.call_mcp_tool(catalog, source)
        with (
            patch.object(sources, "resolve_by_name_or_none", return_value=MagicMock()),
            patch.object(sources, "MCPServerConnection"),
            patch.object(sources, "call_tool", return_value=MCPToolResult(text="no such store", is_error=True)),
        ):
            with self.assertRaises(CatalogSourceError):
                sources.call_mcp_tool(catalog, source)

    def test_a_failed_load_keeps_the_last_good_contents(self):
        """A load that fails records why, schedules the next load, and leaves the contents as they were."""
        catalog = self.new_catalog("test_catalog_source_keeps", {"url": URL})
        with patch.object(sources.safe_http, "fetch", return_value=response_of(json.dumps(contents()))):
            load_catalog(catalog)
        loaded_items = catalog.items
        broken = dict(contents(), items=[{"id": "cola", "name": "Cola"}])
        with (
            patch.object(sources.safe_http, "fetch", return_value=response_of(json.dumps(broken))),
            patch.object(sources, "logger") as logger,
        ):
            self.assertFalse(load_catalog(catalog))
        logger.warning.assert_called_once()
        catalog.refresh_from_db()
        self.assertEqual(catalog.items, loaded_items)
        self.assertIn("aren't valid", catalog.load_error)

    def test_never_loaded(self):
        """A Catalog whose source was never read has no menu yet: spec_of says so, rather than failing to validate."""
        catalog = self.new_catalog("test_catalog_source_never", {"url": URL})
        self.assertFalse(catalog.is_loaded)
        with self.assertRaises(CatalogNotLoadedError):
            spec_of(catalog)

    def test_no_source(self):
        """A Catalog whose manifest lists its contents is loaded already, and has nothing to load."""
        catalog = catalog_of("test_catalog_source_none")
        self.assertTrue(catalog.is_loaded)
        self.assertFalse(load_catalog(catalog))
