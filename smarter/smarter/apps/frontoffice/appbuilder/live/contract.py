"""
The event: what the browser receives when part of a project changes.

An event identifies the part of a project that the page must request again. For example, when a worker saves the file
with the id 42, the browser receives the following :class:`AppEvent`:

.. code-block:: json

   {"kind": "files", "status": "changed", "fileId": 42, "member": null, "activity": null}

The page then requests the project's files from the API.

:data:`project_events` publishes the events, and streams them to the browser. Each project has its own stream.

:class:`AppEvent` is part of two published contracts. The web console generates its TypeScript type from the JSON Schema
of the model, and the platform's OpenAPI document includes the model for the clients of the public API.
"""

from typing import Literal, Optional

from pydantic import Field

from smarter.apps.frontoffice.appbuilder.contract_base import AppBuilderModel
from smarter.lib.django.http.event_stream import EventStreams

AppEventKind = Literal[
    "app", "files", "manifest", "records", "secrets", "folder", "team", "activity", "chat", "deboard", "architecture"
]
"""The part of the project that changed, or ``activity`` when a team member calls a tool."""

AppEventStatus = Literal["changed", "started", "succeeded", "failed"]
"""The nature of the change: an operation ``started``, ``succeeded`` or ``failed``, or data ``changed``."""

AppTeamActivity = Literal["reading", "researching", "writing", "designing", "checking", "working"]
"""The category of work that a tool call represents.

The tool's name and arguments are never sent to the browser.
"""


class AppEvent(AppBuilderModel):
    """
    A notification that part of an App Builder project has changed.

    An event identifies what to reload through the API, which remains the authoritative source. It contains only
    identifiers and statuses, and never private content such as names, paths, messages or error text.
    """

    kind: AppEventKind = Field(..., description="The part of the app that changed.")
    status: AppEventStatus = Field(..., description="What happened to it.")
    file_id: Optional[int] = Field(
        default=None, description="The id of the file or the manifest, for one that changed by itself, or null."
    )
    member: Optional[str] = Field(default=None, description="Who of the team uses a tool, e.g. writer, or null.")
    activity: Optional[AppTeamActivity] = Field(default=None, description="What they do with it, or null.")


project_events = EventStreams("smarter:appbuilder:events:")
"""The event streams of all App Builder projects.

The topic of each stream is the project's id.
"""

__all__ = ["AppEvent", "AppEventKind", "AppEventStatus", "AppTeamActivity", "project_events"]
