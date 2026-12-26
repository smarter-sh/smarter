"""
Progress: how Smarter keeps track of the archive that a worker is building.

Building an archive can take several minutes. A Celery worker does the work, while the web console displays the
progress. The two run in different processes, and share the state of the archive in Redis, as a :class:`DeboardPack`. A
project has at most one archive at a time.

**How it works**

1. The user requests an archive. :func:`begin_pack` creates the state, with the status ``waiting``. If an archive is
   already in progress, :func:`begin_pack` returns the state of that one instead.
2. The worker calls :func:`save_pack` at the start of each step. The status is ``running``, and then ``ready`` or
   ``failed``.
3. The web console reads the state with :func:`pack_of`.
4. The user downloads the archive, and :func:`mark_downloaded` records it. From then on, the user may remove the app.
5. After the app has been removed, :func:`forget_pack` deletes the state.

**Expiry**

The state is temporary. The state of a finished archive expires after one day, at about the time when private storage
deletes the archive itself. The state of an unfinished archive expires after :data:`UNFINISHED_SECONDS`, so that an
archive whose worker was stopped does not block the next one. If Redis loses its data, the user requests a new archive.
"""

import datetime
from typing import Literal, Optional

from django.utils import timezone
from pydantic import Field, ValidationError

from smarter.apps.frontoffice.appbuilder.contract_base import AppBuilderModel
from smarter.apps.frontoffice.appbuilder.folder.channel import (
    KEY_PREFIX,
    new_id,
    redis,
)
from smarter.apps.frontoffice.appbuilder.signals import (
    app_deboard_downloaded,
    app_deboard_initiated,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .differences import AppDifference

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])

UNFINISHED_SECONDS = 35 * 60
"""The lifetime, in seconds, of the state of an unfinished archive.

It exceeds Celery's task time limit of 30 minutes, so the task is no longer running when the state expires.
"""

FINISHED_SECONDS = 24 * 60 * 60
"""The lifetime, in seconds, of the state of a finished archive.

It matches the period for which private storage retains the archive.
"""

LINK_SECONDS = 60 * 60
"""The lifetime, in seconds, of the presigned download URL.

It must not exceed the lifetime of the worker's credentials, because a presigned URL stops working when the credentials
that signed it expire.
"""

PackStatus = Literal["waiting", "running", "ready", "failed"]
PackStep = Literal["", "comparing", "databases", "files", "saving"]


class DeboardPack(AppBuilderModel):
    """
    The state of one archive: its progress, its contents, and its download link.

    :func:`begin_pack` creates a :class:`DeboardPack`, the worker fills in the fields while it builds the archive, and
    Redis stores it as JSON. ``pack_id`` identifies the archive, so that a worker can tell whether the user has since
    requested another one.

    ``url`` gives access to all of the app's data. It is never logged, and
    :class:`~smarter.apps.frontoffice.appbuilder.api.web.contract.AppDeboard`, the version that the web console
    receives, omits it.
    """

    pack_id: str
    status: PackStatus = "waiting"
    step: PackStep = Field(default="", description="What the worker is doing, or empty.")
    problem: str = Field(default="", description="Why it failed, if the person can put it right, or empty.")
    made_at: Optional[datetime.datetime] = Field(default=None, description="When the copy of the data was begun.")
    link_expires_at: Optional[datetime.datetime] = None
    url: str = Field(default="", description="The link. It is a credential: it is never logged.")
    file_name: str = ""
    size_bytes: int = 0
    differences: list[AppDifference] = Field(default_factory=list)
    databases: list[str] = Field(default_factory=list, description="The Databases whose data is in the file.")
    file_stores: list[str] = Field(default_factory=list, description="The FileStores whose files are in the file.")
    left_out: list[str] = Field(
        default_factory=list, description="The Databases and FileStores that hold no data, or none any more."
    )
    is_downloaded: bool = False

    @property
    def is_unfinished(self) -> bool:
        """Whether the archive is still queued or being built."""
        return self.status in ("waiting", "running")

    @property
    def has_link(self) -> bool:
        """Whether the archive is ready and its download URL has not expired."""
        if self.status != "ready" or self.link_expires_at is None:
            return False
        return timezone.now() < self.link_expires_at

    @property
    def stored_names(self) -> set[str]:
        """The names of all Databases and FileStores that the archive accounts for, including those that were empty."""
        return {*self.databases, *self.file_stores, *self.left_out}


def pack_key(project_id: int) -> str:
    """
    Return the Redis key of the state of a project's archive.

    :param project_id: The project's id.
    :returns: The key.
    """
    return f"{KEY_PREFIX}:deboard:{project_id}"


def save_pack(project_id: int, pack: DeboardPack) -> None:
    """
    Save the state of a project's archive, and reset its expiry.

    :param project_id: The project's id.
    :param pack: The state.
    """
    seconds = UNFINISHED_SECONDS if pack.is_unfinished else FINISHED_SECONDS
    redis().set(pack_key(project_id), pack.model_dump_json(), ex=seconds)


def pack_of(project_id: int) -> Optional[DeboardPack]:
    """
    Return the state of a project's archive.

    :param project_id: The project's id.
    :returns: The state, or None if there is none, it has expired, or it cannot be parsed.
    """
    saved = redis().get(pack_key(project_id))
    if saved is None:
        return None
    try:
        return DeboardPack.model_validate_json(saved)  # type: ignore[arg-type]
    except ValidationError:
        # the state was written by a different release of the platform. The user must request a new archive.
        logger.warning("project %s: its download can't be read", project_id)
        return None


def begin_pack(project_id: int) -> tuple[DeboardPack, bool]:
    """
    Create the state of a new archive, unless one is already in progress.

    :param project_id: The project's id.
    :returns: The state, and whether it is new. If it is, the caller must queue the task that builds the archive.
    """
    pack = pack_of(project_id)
    if pack is not None and pack.is_unfinished:
        return pack, False
    pack = DeboardPack(pack_id=new_id())
    save_pack(project_id, pack)
    app_deboard_initiated.send(sender=begin_pack, project_id=project_id, pack_id=pack.pack_id)
    return pack, True


def mark_downloaded(project_id: int, pack: DeboardPack) -> None:
    """
    Record that the user has downloaded the archive.

    :param project_id: The project's id.
    :param pack: The archive's state.
    """
    pack.is_downloaded = True
    # keepttl preserves the key's current expiry.
    redis().set(pack_key(project_id), pack.model_dump_json(), keepttl=True)
    app_deboard_downloaded.send(sender=mark_downloaded, project_id=project_id, pack_id=pack.pack_id)


def forget_pack(project_id: int) -> None:
    """
    Delete the state of a project's archive, e.g. after the app has been removed.

    :param project_id: The project's id.
    """
    redis().delete(pack_key(project_id))


__all__ = [
    "LINK_SECONDS",
    "DeboardPack",
    "PackStatus",
    "PackStep",
    "begin_pack",
    "forget_pack",
    "mark_downloaded",
    "pack_of",
    "save_pack",
]
