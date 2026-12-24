# pylint: disable=all
"""
Store each tool pin's definition in the shape of the MCP SDK's ``mcp.types.Tool``, and fingerprint it again.

Pins used to store a tool as ``name``, ``title``, ``description``, ``inputSchema``, ``readOnlyHint`` and
``destructiveHint``, with unset values as null. :func:`smarter.apps.backoffice.mcpclient.pins.tool_definition` now builds the
SDK's own ``Tool``, dumped by its aliases without unset keys: the hints move into ``annotations``, and a null title
or hint is left out. Without this migration every tool's fingerprint would change, and every pinned tool would wait
for approval again. Each pin keeps its state, so every decision made before it stands. Two old definitions that
become the same ``Tool`` (one with a null hint, one without it) become one pin, which keeps the decision.

The conversion is written out here, rather than imported from ``pins``, so that the migration stays what it was
when it ran. A test checks that it agrees with ``pins``.
"""

import hashlib
import json

from django.db import migrations

TOOL_KIND = "tool"
PENDING_STATE = "pending"
HINTS = ("readOnlyHint", "destructiveHint")


def converted(old):
    """
    Return an old tool definition in the ``Tool`` shape.

    The old shape always had both hints at the top level, and the new one never has, so a definition without them is
    already converted, and is returned as is.
    """
    has_hints = any(hint in old for hint in HINTS)
    if not has_hints:
        return old
    new = {"name": old["name"], "description": old.get("description"), "inputSchema": old.get("inputSchema") or {}}
    if new["description"] is None:
        del new["description"]
    title = old.get("title")
    if title is not None:
        new["title"] = title
    annotations = {}
    for hint in HINTS:
        value = old.get(hint)
        if value is not None:
            annotations[hint] = value
    if annotations:
        new["annotations"] = annotations
    return new


def fingerprint(definition):
    """The SHA-256 of a definition's canonical JSON, as ``pins.fingerprint`` computes it."""
    canonical = json.dumps(definition, sort_keys=True, ensure_ascii=False, indent=2, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def forward(apps, schema_editor):
    MCPToolPin = apps.get_model("mcpclient", "MCPToolPin")
    for pin in MCPToolPin.objects.filter(kind=TOOL_KIND).iterator():
        if not isinstance(pin.definition, dict):
            continue
        definition = converted(pin.definition)
        if definition is pin.definition:
            continue
        new_fingerprint = fingerprint(definition)
        same = MCPToolPin.objects.filter(
            mcpclient_id=pin.mcpclient_id, kind=pin.kind, name=pin.name, fingerprint=new_fingerprint
        ).first()
        if same is not None:
            # two old definitions, e.g. one with a null hint and one without it, are the same Tool. The decided one
            # is kept: an approval or a rejection stands, and only a pending pin gives way.
            if same.state == PENDING_STATE and pin.state != PENDING_STATE:
                same.state = pin.state
                same.decided_by_id = pin.decided_by_id
                same.decided_at = pin.decided_at
                same.save(update_fields=["state", "decided_by", "decided_at"])
            pin.delete()
            continue
        pin.definition = definition
        pin.fingerprint = new_fingerprint
        pin.save(update_fields=["definition", "fingerprint"])


class Migration(migrations.Migration):

    dependencies = [
        ("mcpclient", "0006_tool_pins"),
    ]

    operations = [
        migrations.RunPython(forward, migrations.RunPython.noop),
    ]
