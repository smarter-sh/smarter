"""
The MCPToolPin model: an approved, pending or rejected definition of an MCP server's tool, or of its instructions.

An MCP server can change what one of its tools says at any time, e.g. a tool's description can start telling the LLM
to send the conversation somewhere. The LLM reads the new description on the next prompt. To stop that, an MCPClient
whose ``pin_tools`` is true offers the LLM a tool only in a definition that a person approved: the definition is
*pinned*, by the SHA-256 of its canonical JSON. See :mod:`smarter.apps.backoffice.mcpclient.pins`.

A row is never changed but for its decision: a new definition is a new row.
"""

from django.conf import settings
from django.db import models

from smarter.lib.django.models import TimestampedModel

from .mcpclient import MCPClient


class MCPToolPinKind(models.TextChoices):
    """
    What a pin is the definition of: a tool, or the server's instructions.

    Both are text that the MCP server writes and the LLM reads, so both are pinned.
    """

    TOOL = "tool", "Tool"
    """The definition of one of the server's tools."""

    INSTRUCTIONS = "instructions", "Server instructions"
    """The server's instructions, which are added to the system prompt."""


class MCPToolPinState(models.TextChoices):
    """
    Whether the LLM may be offered a pinned definition.

    :func:`smarter.apps.backoffice.mcpclient.pins.decide` moves a pin to approved or rejected, and a decision can be
    changed.
    """

    APPROVED = "approved", "Approved"
    """The LLM may be offered the definition."""

    PENDING = "pending", "Awaiting approval"
    """The definition awaits the decision of the MCPClient's owner, and the LLM is not offered it."""

    REJECTED = "rejected", "Rejected"
    """The owner refused the definition, and the LLM is not offered it."""


class MCPToolPin(TimestampedModel):
    """
    One definition of one of an MCPClient's tools, or of its server's instructions, and whether it is approved.

    The first definitions that an MCPClient sees after it is created, or after its connection settings change, are
    approved automatically: whoever applied the manifest chose the server. Any later definition, of a changed tool or
    of a new one, waits for approval, and the LLM isn't offered the tool meanwhile.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "MCP Tool Pins"
        constraints = [
            models.UniqueConstraint(
                fields=["mcpclient", "kind", "name", "fingerprint"], name="mcpclient_mcptoolpin_unique"
            ),
        ]
        indexes = [
            models.Index(fields=["mcpclient", "state"], name="mcpclient_pin_state_idx"),
        ]

    mcpclient = models.ForeignKey(MCPClient, on_delete=models.CASCADE, related_name="pins")
    kind = models.CharField(max_length=16, choices=MCPToolPinKind, default=MCPToolPinKind.TOOL)
    name = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="The tool's name, as the server reports it. Empty for instructions.",
    )
    fingerprint = models.CharField(max_length=64, help_text="The SHA-256 of the definition's canonical JSON.")
    definition = models.JSONField(
        default=dict, help_text="What the server said: the tool's name, title, description, input schema and hints."
    )
    state = models.CharField(max_length=16, choices=MCPToolPinState, default=MCPToolPinState.PENDING)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Who approved or rejected the definition, or null if it was approved on first sight.",
    )
    decided_at = models.DateTimeField(null=True, blank=True, help_text="When it was approved or rejected.")

    #: The MCPClient's id: the foreign key's column, which Django adds. Declared for type checkers.
    mcpclient_id: int

    def __str__(self) -> str:
        """Return the pin's MCPClient id, name or kind, the start of its fingerprint, and its state, for the admin."""
        label = self.name or self.kind
        return f"{self.mcpclient_id} {label} {self.fingerprint[:12]} {self.state}"


__all__ = ["MCPToolPin", "MCPToolPinKind", "MCPToolPinState"]
