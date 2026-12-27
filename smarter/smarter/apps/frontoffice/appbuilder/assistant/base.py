"""
What all of App Builder's tools share: how a tool receives its arguments, and how it reports its result.

A tool is a Python function that App Builder's LLM can use. To use a tool, the LLM replies with the tool's name and the tool's
arguments, as JSON. Smarter runs the tool, and sends the result back to the LLM. The LLM sometimes makes mistakes in the arguments,
such as a misspelled name or a missing value, so every tool works in the same three steps:

1. **Smarter validates the arguments** with a Pydantic model. Each tool has a model of its own, in ``tools.py``. The model is a
   subclass of :class:`ToolArguments`, or of :class:`TextArguments` if the tool writes text to a file.
2. **The tool does its work**, for example saves a manifest.
3. **The tool returns an** :class:`AppToolResult`, whose ``status`` says whether the tool succeeded.

**How the LLM corrects its mistakes**

If the LLM makes a mistake, Smarter returns :func:`invalid`, an :class:`AppToolResult` whose message explains the mistake. The LLM
reads the message, corrects the arguments, and uses the tool again.

For example, the LLM edits a file by giving the old text and the new text. :func:`edited_text` makes the replacement only if the old
text occurs exactly once in the file. If the old text occurs twice, :func:`edited_text` returns a message that tells the LLM to
include more of the surrounding text:

.. code-block:: python

   text = "The clinic opens at 8. The pharmacy opens at 8."

   edited_text("docs/Design.md", text, "clinic opens at 8", "clinic opens at 9")
   # ("The clinic opens at 9. The pharmacy opens at 8.", "")

   edited_text("docs/Design.md", text, "opens at 8", "opens at 9")
   # (None, "oldText: docs/Design.md has this text 2 times. Add the text around it.")
"""

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, JsonValue

FUNCTION_NAME_PREFIX = "smarter_app_"
"""The prefix of the function names of App Builder's tools."""


class ToolArguments(BaseModel):
    """
    The base class of the models that validate a tool's arguments.

    :class:`ToolArguments` rejects an argument that the tool does not define, so that the LLM learns of a misspelled argument name.
    It also strips leading and trailing whitespace from each value.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TextArguments(BaseModel):
    """
    The base class of the argument models of tools that write text to a file.

    :class:`TextArguments` preserves leading and trailing whitespace, because whitespace is significant in a file. For example,
    indentation is part of the syntax of a YAML manifest. Like :class:`ToolArguments`, :class:`TextArguments` rejects an argument
    that the tool does not define.
    """

    model_config = ConfigDict(extra="forbid")


class ManifestResult(BaseModel):
    """
    The outcome of applying one manifest: applied, skipped or failed, and the reason.

    The ``smarter_app_apply`` tool returns a :class:`ManifestResult` for each manifest to the LLM, which corrects a
    manifest that failed. The Apply button of the page uses the same class, and the web console's API converts it to an
    :class:`~smarter.apps.frontoffice.appbuilder.api.web.contract.AppApplyItem`.

    ``message`` is the reason that the manifest was skipped or failed. If the manifest creates or updates an LLMClient,
    ``url`` is the workbench page where the user can test the LLMClient.
    """

    path: str
    kind: str
    name: str
    status: Literal["applied", "skipped", "failed"]
    message: str = Field(default="", description="Why it was skipped or failed.")
    url: str = Field(default="", description="Where the person tries an LLMClient, in the web console's workbench.")


class AppToolResult(BaseModel):
    """
    The result that every tool returns to the LLM.

    ``status`` says what happened:

    - ``saved``, ``found``, ``applied``, ``ran`` or ``started``: the tool succeeded.
    - ``invalid``: Smarter rejected the arguments, and changed nothing. ``message`` tells the LLM what to correct.
    - ``failed``: the tool attempted the operation, and the operation failed. For example, the platform rejected a manifest.

    Each tool sets the fields that apply to its result. Smarter omits the fields that are None from what it sends to the LLM.
    """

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
