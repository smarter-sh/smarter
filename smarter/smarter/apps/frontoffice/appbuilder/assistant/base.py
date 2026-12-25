"""
Common definitions for App Builder's tools: the base classes of their arguments, and the result that they return.

Each tool validates the LLM's arguments with a Pydantic model that is derived from :class:`ToolArguments` or
:class:`TextArguments`, and returns an :class:`AppToolResult`.
"""

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, JsonValue

FUNCTION_NAME_PREFIX = "smarter_app_"
"""The prefix of the function names of App Builder's tools."""


class ToolArguments(BaseModel):
    """The base class of the tools' argument models, which rejects unknown arguments and strips whitespace."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TextArguments(BaseModel):
    """
    The base class of the argument models of tools that write file content.

    Unlike :class:`ToolArguments`, it preserves leading and trailing whitespace, which is significant in a file.
    """

    model_config = ConfigDict(extra="forbid")


class ManifestResult(BaseModel):
    """The outcome of applying a manifest."""

    path: str
    kind: str
    name: str
    status: Literal["applied", "skipped", "failed"]
    message: str = Field(default="", description="Why it was skipped or failed.")
    url: str = Field(default="", description="Where the person tries an LLMClient, in the web console's workbench.")


class AppToolResult(BaseModel):
    """The result of a tool call, as returned to the LLM."""

    status: Literal["saved", "found", "invalid", "applied", "failed", "ran", "started"] = Field(
        description="What happened."
    )
    message: str = Field(default="", description="What to correct, or to know, or the keys of what was recorded.")
    matches: Optional[list[JsonValue]] = Field(default=None, description="The messages or the apps that were found.")
    content: Optional[str] = Field(default=None, description="The file that was read.")
    exit_code: Optional[int] = Field(default=None, description="The command's, which is 0 if it succeeded.")
    results: Optional[list[ManifestResult]] = Field(default=None, description="What became of each manifest.")


def invalid(message: str) -> AppToolResult:
    """
    Create the result of a tool call that was rejected, and that had no effect.

    :param message: The reason, and what the LLM should correct.
    :returns: The result.
    """
    return AppToolResult(status="invalid", message=message)


def edited_text(path: str, text: str, old_text: str, new_text: str) -> tuple[Optional[str], str]:
    """
    Replace the only occurrence of a passage in a text.

    :param path: The file's path, for use in error messages.
    :param text: The file's current text.
    :param old_text: The passage to replace.
    :param new_text: The replacement.
    :returns: The new text and an empty message. If the passage does not occur exactly once, None and an error message
        for the LLM.
    """
    count = text.count(old_text)
    if count == 0:
        return None, f"oldText: {path} doesn't have this text."
    if count > 1:
        return None, f"oldText: {path} has this text {count} times. Add the text around it."
    return text.replace(old_text, new_text), ""


__all__ = [
    "FUNCTION_NAME_PREFIX",
    "AppToolResult",
    "ManifestResult",
    "TextArguments",
    "ToolArguments",
    "edited_text",
    "invalid",
]
