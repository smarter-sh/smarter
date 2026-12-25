"""What App Builder's tools have in common: the form of their arguments, and of what they tell the LLM."""

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, JsonValue

FUNCTION_NAME_PREFIX = "smarter_app_"
"""The prefix of the App Builder tools' function names."""


class ToolArguments(BaseModel):
    """The base class of the tools' arguments, which refuses one that a tool doesn't have."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TextArguments(BaseModel):
    """The base class of the arguments of a tool that writes a file, whose white space is part of the file."""

    model_config = ConfigDict(extra="forbid")


class ManifestResult(BaseModel):
    """What became of applying one manifest."""

    path: str
    kind: str
    name: str
    status: Literal["applied", "skipped", "failed"]
    message: str = Field(default="", description="Why it was skipped or failed.")
    url: str = Field(default="", description="Where the person tries an LLMClient, in the web console's workbench.")


class AppToolResult(BaseModel):
    """What an App Builder tool tells the LLM."""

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
    Return what a tool tells the LLM when it did nothing.

    :param message: What to correct.
    :returns: The result.
    """
    return AppToolResult(status="invalid", message=message)


def edited_text(path: str, text: str, old_text: str, new_text: str) -> tuple[Optional[str], str]:
    """
    Replace the one occurrence of a passage in a file.

    :param path: The file's path, for the message.
    :param text: The file's text.
    :param old_text: The passage.
    :param new_text: What to put in its place.
    :returns: The new text and an empty message, or None and what to correct, unless the passage occurs exactly once.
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
