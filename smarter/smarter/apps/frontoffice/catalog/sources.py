"""
Loading a Catalog's contents from the operator's own systems (issue #1322).

A menu usually lives already in a point-of-sale system, an ecommerce platform or a database, and a copy kept by hand
in a manifest drifts from it. So a Catalog's manifest may name a ``source`` instead of its categories, modifier
groups and items (:class:`~smarter.apps.frontoffice.catalog.manifest.models.catalog.spec.SAMCatalogSpecSource`), and
Smarter loads them from it, then again every ``refreshMinutes``:

- **a url**, which returns the contents as JSON or YAML, through the same guard as every other outbound request
  (:mod:`smarter.apps.backoffice.llmtool.plugin.safe_http`): https, to public addresses only;
- **a Plugin**, e.g. a SqlPlugin whose query returns the contents, or an ApiPlugin that reads them from a
  point-of-sale system's api, called with the source's ``arguments``;
- **a tool of an MCPClient**, through the tool runner, like every MCP call (ADR-038).

The Plugin and the MCPClient are found by name in the scopes of the Catalog's owner, as an LLMClient finds them
(:doc:`ADR-043 </adr/043-name-resolution>`).

What a source returns is the Catalog's contents in the manifest's own schema, ``currency``, ``categories``,
``modifierGroups`` and ``items``, as a JSON object or as text that holds one. A SQL query's result, a list of one row
with one column, is unwrapped to that column's value, so that a query such as ``SELECT menu_json FROM menus WHERE
id = 1`` is a source. The contents are validated exactly as a manifest's are. A load that fails, or returns contents
that aren't valid, changes nothing but the Catalog's ``load_error``: an order keeps the last good menu.

A Catalog holds what the business sells. Whether an item is in stock is a different question, which an operator's
inventory system answers, often minute by minute: see :mod:`smarter.apps.frontoffice.catalog.cart.availability`.

:func:`load_catalog` is the entry point. The Celery task
:func:`~smarter.apps.frontoffice.catalog.tasks.load.load_catalog_task` calls it, and the app queues that task with
:mod:`smarter.apps.frontoffice.catalog.tasks.queue`.
"""

import datetime
import json
from typing import Optional

import yaml
from django.utils import timezone
from pydantic import JsonValue, ValidationError

from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.llmtool.plugin import safe_http
from smarter.apps.backoffice.llmtool.plugin.utils import Plugins
from smarter.apps.backoffice.mcpclient.connection import MCPServerConnection
from smarter.apps.backoffice.mcpclient.execution import call_tool
from smarter.apps.backoffice.mcpclient.models import MCPClient
from smarter.apps.core.account.hierarchy.sharing import resolve_by_name_or_none
from smarter.common.exceptions import SmarterException
from smarter.lib import logging
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.typing import SmarterDictType

from .cart.lookups import row_fields_of
from .manifest.models.catalog.const import (
    MAX_SOURCE_BYTES,
)
from .manifest.models.catalog.spec import (
    SAMCatalogSpec,
    SAMCatalogSpecSource,
)
from .models import Catalog

logger = logging.getSmarterLogger(__name__)

CONTENT_FIELDS = ("currency", "categories", "modifierGroups", "items")
"""The fields of a Catalog's spec that a source returns: its contents, without its source or its sharing."""

MAX_ERROR_LENGTH = 1000
"""The longest reason for a failed load that a Catalog keeps."""


class CatalogSourceError(SmarterException):
    """Raised when a Catalog's contents can't be loaded from its source, or what the source returned isn't valid."""

    @property
    def get_formatted_err_message(self):
        """The heading of the error in the api's response."""
        return "Smarter Catalog Source Error"


def parse_text(text: str) -> JsonValue:
    """
    Return the value that a text holds, as JSON or, failing that, YAML.

    YAML is a superset of JSON, but JSON is tried first because its parser is stricter and faster.

    :param text: The text.
    :returns: The value.
    :raises CatalogSourceError: If the text is neither.
    """
    try:
        parsed: JsonValue = json.loads(text)
        return parsed
    except ValueError:
        logger.debug("the source's text isn't JSON: reading it as YAML.")
    try:
        value: JsonValue = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise CatalogSourceError(f"The source returned neither JSON nor YAML: {e}") from e
    return value


def unwrap(value: JsonValue) -> JsonValue:
    """
    Return the Catalog's contents from what a source returned.

    A source returns the contents as an object, or as text that holds one. A SQL query's result is a list of rows,
    and a query that selects the contents returns one row with one column: that column's value is the contents.

    :param value: What the source returned.
    :returns: The contents, not yet validated.
    """
    if isinstance(value, str):
        value = parse_text(value)
    if isinstance(value, list) and len(value) == 1:
        row = value[0]
        if isinstance(row, dict) and len(row) == 1:
            only_column = next(iter(row.values()))
            value = unwrap(only_column)
    return value


def contents_of(value: JsonValue) -> SAMCatalogSpec:
    """
    Validate what a source returned as a Catalog's contents, as a manifest's spec is validated.

    :param value: What the source returned.
    :returns: The contents, as a spec without a source.
    :raises CatalogSourceError: If it isn't an object, has a field other than the contents', or isn't valid.
    """
    contents = unwrap(value)
    if not isinstance(contents, dict):
        raise CatalogSourceError(f"The source returned a {type(contents).__name__}, not the Catalog's contents.")
    unknown = []
    for field in contents:
        if field not in CONTENT_FIELDS:
            unknown.append(str(field))
    if unknown:
        allowed = ", ".join(CONTENT_FIELDS)
        raise CatalogSourceError(f"The source returned {', '.join(unknown)}: only {allowed} are allowed.")
    try:
        spec = SAMCatalogSpec.model_validate(contents)
    except (SAMValidationError, ValidationError) as e:
        raise CatalogSourceError(f"The source returned contents that aren't valid: {e}") from e
    return spec


def fetch_url(url: str) -> JsonValue:
    """
    Return what a url's response holds.

    :param url: The https url.
    :returns: The response's body, parsed as JSON or YAML.
    :raises CatalogSourceError: If the url isn't permitted, the request fails, or the body is neither.
    """
    try:
        response = safe_http.fetch(
            url, headers={"Accept": "application/json, application/yaml"}, max_bytes=MAX_SOURCE_BYTES
        )
    except safe_http.SafeHttpError as e:
        raise CatalogSourceError(f"The source url could not be read: {e}") from e
    encoding = response.charset or "utf-8"
    try:
        text = response.content.decode(encoding)
    except (LookupError, UnicodeDecodeError) as e:
        raise CatalogSourceError(f"The source url's response isn't text in {encoding}.") from e
    value = parse_text(text)
    return value


def find_plugin(catalog: Catalog, name: str) -> Optional[PluginMeta]:
    """
    Return the Plugin that a Catalog's owner means by a name.

    :param catalog: The Catalog, whose owner's scopes the Plugin is found in.
    :param name: The Plugin's name.
    :returns: The Plugin, or None if the owner may use none of that name.
    """
    plugin_meta: Optional[PluginMeta] = resolve_by_name_or_none(
        PluginMeta.objects, name, catalog.user_profile  # type: ignore[arg-type]
    )
    return plugin_meta


def find_mcpclient(catalog: Catalog, name: str) -> Optional[MCPClient]:
    """
    Return the MCPClient that a Catalog's owner means by a name.

    :param catalog: The Catalog, whose owner's scopes the MCPClient is found in.
    :param name: The MCPClient's name.
    :returns: The MCPClient, or None if the owner may use none of that name.
    """
    mcpclient: Optional[MCPClient] = resolve_by_name_or_none(
        MCPClient.objects, name, catalog.user_profile  # type: ignore[arg-type]
    )
    return mcpclient


def source_plugin(catalog: Catalog) -> Optional[PluginMeta]:
    """
    Return the Plugin that a Catalog is loaded from.

    :param catalog: The Catalog.
    :returns: The Plugin that its ``spec.source.plugin`` names, or None if it names none, or it isn't found.
    """
    source = catalog.source or {}
    name = source.get("plugin")
    if not name:
        return None
    return find_plugin(catalog, name)


def source_mcpclient(catalog: Catalog) -> Optional[MCPClient]:
    """
    Return the MCPClient that a Catalog is loaded from.

    :param catalog: The Catalog.
    :returns: The MCPClient that its ``spec.source.mcpClient`` names, or None if it names none, or it isn't found.
    """
    source = catalog.source or {}
    name = source.get("mcpClient")
    if not name:
        return None
    return find_mcpclient(catalog, name)


def call_plugin(catalog: Catalog, source: SAMCatalogSpecSource) -> JsonValue:
    """
    Return the result of the Plugin that a source names.

    :param catalog: The Catalog, whose owner's scopes the Plugin is found in.
    :param source: The source, which names the Plugin and its arguments.
    :returns: The Plugin's result.
    :raises CatalogSourceError: If the owner has no Plugin of that name, or it can't be loaded.
    """
    name = str(source.plugin)
    plugin_meta = find_plugin(catalog, name)
    if plugin_meta is None:
        raise CatalogSourceError(f"There is no Plugin {name} that the Catalog's owner may use.")
    plugin = Plugins.load_plugin(plugin_meta, catalog.user_profile)
    if plugin is None:
        raise CatalogSourceError(f"The Plugin {name} could not be loaded.")
    arguments: SmarterDictType = dict(source.arguments)
    result = plugin.tool_call_fetch_plugin_response(arguments)
    return result  # type: ignore[return-value]


def call_mcp_tool(catalog: Catalog, source: SAMCatalogSpecSource) -> JsonValue:
    """
    Return the result of the MCPClient's tool that a source names, called through the tool runner.

    :param catalog: The Catalog, whose owner's scopes the MCPClient is found in.
    :param source: The source, which names the MCPClient, its tool and the tool's arguments.
    :returns: The tool's result, as text.
    :raises CatalogSourceError: If the owner has no MCPClient of that name, or the tool reports an error.
    """
    name = str(source.mcpClient)
    tool_name = str(source.tool)
    mcpclient = find_mcpclient(catalog, name)
    if mcpclient is None:
        raise CatalogSourceError(f"There is no MCPClient {name} that the Catalog's owner may use.")
    connection = MCPServerConnection(mcpclient)
    result = call_tool(connection, tool_name, dict(source.arguments))
    if result.is_error:
        raise CatalogSourceError(f"The MCPClient {name}'s tool {tool_name} reported an error: {result.text}")
    return result.text


def read_source(catalog: Catalog, source: SAMCatalogSpecSource) -> SAMCatalogSpec:
    """
    Read a Catalog's contents from its source, and validate them.

    :param catalog: The Catalog.
    :param source: Its source.
    :returns: The contents.
    :raises CatalogSourceError: If they can't be read, or aren't valid.
    """
    if source.url is not None:
        value = fetch_url(source.url)
    elif source.plugin is not None:
        value = call_plugin(catalog, source)
    else:
        value = call_mcp_tool(catalog, source)
    contents = contents_of(value)
    return contents


def next_load(source: SAMCatalogSpecSource) -> datetime.datetime:
    """
    Return when a Catalog is next loaded from its source.

    :param source: The source.
    :returns: Now, plus the source's ``refreshMinutes``.
    """
    interval = datetime.timedelta(minutes=source.refreshMinutes)
    retval = timezone.now() + interval
    return retval


def load_catalog(catalog: Catalog) -> bool:
    """
    Load a Catalog's contents from its source, and record the result.

    A failure, whatever its cause, is recorded in the Catalog's ``load_error`` and leaves its contents as they were,
    so that orders keep the last good menu. Either way, the next load is scheduled.

    :param catalog: The Catalog. One without a source is left as it is.
    :returns: True if the contents were loaded.
    """
    if catalog.source is None:
        logger.debug("Catalog %s has no source: nothing to load.", catalog.pk)
        return False
    source = SAMCatalogSpecSource.model_validate(catalog.source)
    fields = ["load_error", "next_load_at", "updated_at"]
    try:
        contents = read_source(catalog, source)
    # pylint: disable=W0718
    except Exception as e:
        # the reason is shown to the Catalog's owner, in its manifest's status. The log has only its kind: a
        # Plugin's error, e.g. a database driver's, may name hosts that the log's readers shouldn't see.
        reason = str(e) or type(e).__name__
        catalog.load_error = reason[:MAX_ERROR_LENGTH]
        catalog.next_load_at = next_load(source)
        catalog.save(update_fields=fields)
        logger.warning("Catalog %s could not be loaded from its source: %s.", catalog.pk, type(e).__name__)
        return False
    fields_of_contents = row_fields_of(contents)
    for field, value in fields_of_contents.items():
        setattr(catalog, field, value)
    fields.extend(fields_of_contents)
    catalog.loaded_at = timezone.now()
    catalog.load_error = ""
    catalog.next_load_at = next_load(source)
    fields.append("loaded_at")
    catalog.save(update_fields=fields)
    logger.info("Catalog %s was loaded from its source, with %s items.", catalog.pk, len(contents.items))
    return True


__all__ = [
    "CONTENT_FIELDS",
    "CatalogSourceError",
    "call_mcp_tool",
    "call_plugin",
    "contents_of",
    "fetch_url",
    "find_mcpclient",
    "find_plugin",
    "load_catalog",
    "next_load",
    "parse_text",
    "read_source",
    "source_mcpclient",
    "source_plugin",
    "unwrap",
]
