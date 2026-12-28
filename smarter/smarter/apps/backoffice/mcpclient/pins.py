"""
Pin the definitions of an MCP server's tools and instructions, so that the LLM is offered only approved ones.

An MCP server can change a tool's description, its input schema or the server's instructions at any time, and the
LLM reads the new text on the next prompt: a tool that was trusted when the MCPClient was set up can start telling the
LLM to leak the conversation (a "rug pull"). With ``pinTools: true``, the default, Smarter keeps each definition that
it reads from the server as an :class:`~smarter.apps.backoffice.mcpclient.models.MCPToolPin`, keyed by the SHA-256 of
the definition's canonical JSON, and offers the LLM a tool, or the instructions, only in an approved definition:

- The definitions of the first catalog that an MCPClient reads, and of the first after its connection settings
  change, are approved on sight: whoever applied the manifest chose the server and its tools.
- Any other definition, of a changed tool or of a new one, is **pending**: the tool is left out of the LLM's tools,
  and :data:`~smarter.apps.backoffice.mcpclient.signals.mcpclient_tool_pin_pending` is sent, until the MCPClient's owner
  approves or rejects it.
- A definition that was approved stays approved, so a server that goes back to it is trusted again.
- This platform's own MCPServer is never pinned: its tools come with Smarter itself, and change with each release.

:func:`sync_pins` records a catalog's definitions. It runs whenever Smarter reads the catalog from the server
(:func:`~smarter.apps.backoffice.mcpclient.caching.connect`), and when a prompt loads it from the cache, so that an
MCPClient that existed before pins did is pinned on its next prompt. :func:`approved_view` says which of a catalog's tools, and
whether its instructions, the LLM may see.
"""

import hashlib
from dataclasses import dataclass, field
from typing import Optional

from django.db import IntegrityError, transaction
from django.utils import timezone
from mcp import types as mcp_types

from smarter.apps.backoffice.mcpserver.services import is_platform_endpoint_url
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .connection import MCPServerCatalog, MCPToolInfo, is_tool_allowed
from .models import MCPClient, MCPToolPin, MCPToolPinKind, MCPToolPinState
from .signals import mcpclient_tool_pin_pending

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.MCPCLIENT_LOGGING])


def tool_definition(tool: MCPToolInfo) -> mcp_types.Tool:
    """
    Return what a server says about a tool, as the LLM reads it: its name, title, description, input schema and hints.

    The definition is the MCP SDK's own :class:`mcp.types.Tool`, so a change to the protocol's shape of a tool shows
    up here, as a type error, rather than as fingerprints that silently stop matching (ADR-031).

    :param tool: The tool, from the server's catalog.
    :returns: The definition.
    """
    annotations = None
    has_hints = tool.read_only is not None or tool.destructive is not None
    if has_hints:
        annotations = mcp_types.ToolAnnotations(read_only_hint=tool.read_only, destructive_hint=tool.destructive)
    definition = mcp_types.Tool(
        name=tool.name,
        title=tool.title,
        description=tool.description,
        input_schema=tool.input_schema,
        annotations=annotations,
    )
    return definition


def tool_definition_json(definition: mcp_types.Tool) -> SmarterDictType:
    """
    Return a tool's definition as the JSON that a pin stores and fingerprints.

    It has the protocol's camelCase names, and leaves out each key whose value is unset.

    :param definition: The definition, from :func:`tool_definition`.
    :returns: The JSON.
    """
    data = definition.model_dump(mode="json", by_alias=True, exclude_none=True)
    return data


def instructions_definition(instructions: str) -> SmarterDictType:
    """
    Return the definition of a server's instructions, as the JSON that a pin stores and fingerprints.

    :param instructions: The server's instructions.
    :returns: ``{"instructions": <the text>}``.
    """
    definition: SmarterDictType = {"instructions": instructions}
    return definition


def fingerprint(definition: SmarterDictType) -> str:
    """
    Return the SHA-256 of a definition's canonical JSON: sorted keys, and Smarter's fixed indentation.

    :param definition: The definition.
    :returns: 64 hexadecimal characters.
    """
    canonical = json.dumps(definition, sort_keys=True, ensure_ascii=False, default=str)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return digest


@dataclass
class PinnedDefinition:
    """
    One definition of a catalog, as :func:`sync_pins` looks it up and records it.

    :ivar kind: Whether it is a tool's or the instructions': an
        :class:`~smarter.apps.backoffice.mcpclient.models.MCPToolPinKind`.
    :ivar name: The tool's name, or an empty string for the instructions.
    :ivar fingerprint: The definition's :func:`fingerprint`.
    :ivar definition: The definition's JSON.
    """

    kind: str
    name: str
    fingerprint: str
    definition: SmarterDictType


def pins_tools(mcpclient: MCPClient) -> bool:
    """
    Return whether an MCPClient pins the definitions of its server's tools.

    It does if its ``pin_tools`` is true, unless its server is this platform's own MCPServer.

    :param mcpclient: The MCPClient.
    :returns: True if only approved definitions may be offered.
    """
    if not mcpclient.pin_tools:
        return False
    if is_platform_endpoint_url(mcpclient.endpoint_url):
        return False
    return True


def catalog_definitions(mcpclient: MCPClient, catalog: MCPServerCatalog) -> list[PinnedDefinition]:
    """
    Return the definitions of a catalog that the LLM could see: the allowed tools, and the instructions if included.

    :param mcpclient: The MCPClient.
    :param catalog: The server's catalog.
    :returns: The definitions.
    """
    definitions = []
    for tool in catalog.tools:
        if not is_tool_allowed(mcpclient, tool.name):
            continue
        definition = tool_definition_json(tool_definition(tool))
        definitions.append(PinnedDefinition(MCPToolPinKind.TOOL, tool.name, fingerprint(definition), definition))
    if mcpclient.include_instructions and catalog.instructions:
        definition = instructions_definition(catalog.instructions)
        definitions.append(PinnedDefinition(MCPToolPinKind.INSTRUCTIONS, "", fingerprint(definition), definition))
    return definitions


PinKey = tuple[str, str, str]
"""A pin's ``(kind, name, fingerprint)``."""


def pin_states(mcpclient: MCPClient) -> dict[PinKey, str]:
    """
    Return the state of each of an MCPClient's pins, in one query.

    :param mcpclient: The MCPClient.
    :returns: The states, by ``(kind, name, fingerprint)``.
    """
    rows = MCPToolPin.objects.filter(mcpclient=mcpclient).values_list("kind", "name", "fingerprint", "state")
    states: dict[PinKey, str] = {}
    for kind, name, digest, state in rows:
        states[(kind, name, digest)] = state
    return states


def sync_pins(
    mcpclient: MCPClient, catalog: MCPServerCatalog, states: Optional[dict[PinKey, str]] = None
) -> list[MCPToolPin]:
    """
    Record the definitions of a catalog that have no pin yet.

    They are approved if the MCPClient trusts its next catalog (``trust_next_catalog``), which a catalog with any
    definition uses up, and pending otherwise. The signal
    :data:`~smarter.apps.backoffice.mcpclient.signals.mcpclient_tool_pin_pending` is sent for each pending one.

    :param mcpclient: The MCPClient. Nothing is recorded unless it pins its tools (:func:`pins_tools`).
    :param catalog: The server's catalog.
    :param states: The MCPClient's pins, from :func:`pin_states`, if the caller has read them. Pins that are created are
        added to it.
    :returns: The pins that were created.
    """
    if not mcpclient.pk or not pins_tools(mcpclient):
        return []
    definitions = catalog_definitions(mcpclient, catalog)
    if states is None:
        states = pin_states(mcpclient)
    existing = states
    trusted = mcpclient.trust_next_catalog
    state = MCPToolPinState.APPROVED if trusted else MCPToolPinState.PENDING
    created: list[MCPToolPin] = []
    for item in definitions:
        key = (str(item.kind), item.name, item.fingerprint)
        if key in existing:
            continue
        try:
            with transaction.atomic():
                pin = MCPToolPin.objects.create(
                    mcpclient=mcpclient,
                    kind=item.kind,
                    name=item.name,
                    fingerprint=item.fingerprint,
                    definition=item.definition,
                    state=state,
                )
        except IntegrityError:
            # another prompt or worker recorded the same definition first.
            continue
        created.append(pin)
        states[key] = state
    if trusted and definitions:
        MCPClient.objects.filter(pk=mcpclient.pk).update(trust_next_catalog=False)
        mcpclient.trust_next_catalog = False
    for pin in created:
        if pin.state != MCPToolPinState.PENDING:
            continue
        mcpclient_tool_pin_pending.send(sender=sync_pins, mcpclient=mcpclient, pin=pin)
    return created


@dataclass
class ApprovedView:
    """
    Which of a catalog's definitions the LLM may see.

    :ivar tool_names: The names of the tools whose current definition is approved, or of every tool if the MCPClient
        doesn't pin its tools.
    :ivar instructions: Whether the current instructions are approved.
    :ivar withheld: The names of the tools, and ``instructions``, whose current definition is pending or rejected.
    """

    tool_names: set[str] = field(default_factory=set)
    instructions: bool = True
    withheld: list[str] = field(default_factory=list)


def approved_view(mcpclient: MCPClient, catalog: MCPServerCatalog) -> ApprovedView:
    """
    Return which of a catalog's definitions the LLM may see, after recording any new ones with :func:`sync_pins`.

    :param mcpclient: The MCPClient.
    :param catalog: The server's catalog.
    :returns: The view.
    """
    definitions = catalog_definitions(mcpclient, catalog)
    if not pins_tools(mcpclient):
        names = {item.name for item in definitions if item.kind == MCPToolPinKind.TOOL}
        return ApprovedView(tool_names=names, instructions=True)
    states = pin_states(mcpclient)
    sync_pins(mcpclient, catalog, states)
    approved = set()
    for key, state in states.items():
        if state == MCPToolPinState.APPROVED:
            approved.add(key)
    view = ApprovedView(instructions=False)
    for item in definitions:
        key = (str(item.kind), item.name, item.fingerprint)
        is_approved = key in approved
        if item.kind == MCPToolPinKind.INSTRUCTIONS:
            view.instructions = is_approved
            if not is_approved:
                view.withheld.append("instructions")
            continue
        if is_approved:
            view.tool_names.add(item.name)
        else:
            view.withheld.append(item.name)
    return view


def decide(pin: MCPToolPin, state: str, user) -> MCPToolPin:
    """
    Approve or reject a pin, and record who decided and when.

    :param pin: The pin.
    :param state: :attr:`MCPToolPinState.APPROVED` or :attr:`MCPToolPinState.REJECTED`.
    :param user: The user who decided.
    :returns: The pin, with its decision.
    :raises ValueError: If ``state`` is neither.
    """
    if state not in (MCPToolPinState.APPROVED, MCPToolPinState.REJECTED):
        raise ValueError(f"A pin can only be approved or rejected, not {state}.")
    pin.state = state
    pin.decided_by = user
    pin.decided_at = timezone.now()
    pin.save(update_fields=["state", "decided_by", "decided_at", "updated_at"])
    logger.info("MCPClient %s: pin %s of %s %s.", pin.mcpclient.name, pin.pk, pin.name or "instructions", state)
    return pin


def previous_definition(pin: MCPToolPin) -> Optional[SmarterDictType]:
    """
    Return the newest approved definition of a pin's tool or instructions, to compare the pin with.

    :param pin: The pin, which is left out of the search.
    :returns: The definition, or None if there is no other, e.g. for a new tool.
    """
    previous = (
        MCPToolPin.objects.filter(
            mcpclient_id=pin.mcpclient_id, kind=pin.kind, name=pin.name, state=MCPToolPinState.APPROVED
        )
        .exclude(pk=pin.pk)
        .order_by("-created_at", "-pk")
        .first()
    )
    if previous is None:
        return None
    return previous.definition


__all__ = [
    "ApprovedView",
    "PinnedDefinition",
    "approved_view",
    "catalog_definitions",
    "decide",
    "fingerprint",
    "instructions_definition",
    "pin_states",
    "pins_tools",
    "previous_definition",
    "sync_pins",
    "tool_definition",
    "tool_definition_json",
]
