"""
How far the download of an app is, in Redis.

It is no record: the file is deleted after a day, and what is known about it expires with it. If Redis restarts, the
person prepares the file again.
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
"""How long an unfinished file is waited for.

Celery ends a task after 30 minutes, so its worker has stopped by then.
"""

FINISHED_SECONDS = 24 * 60 * 60
"""How long a finished file is known: as long as private storage keeps it."""

LINK_SECONDS = 60 * 60
"""How long the link works: no longer than the credentials of the worker that signs it."""

PackStatus = Literal["waiting", "running", "ready", "failed"]
PackStep = Literal["", "comparing", "databases", "files", "saving"]


class DeboardPack(AppBuilderModel):
    """The file that takes an app out of Smarter, and how far it is."""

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
        """Whether a worker has yet to finish it."""
        return self.status in ("waiting", "running")

    @property
    def has_link(self) -> bool:
        """Whether the link still works."""
        if self.status != "ready" or self.link_expires_at is None:
            return False
        return timezone.now() < self.link_expires_at

    @property
    def stored_names(self) -> set[str]:
        """The Databases and FileStores that it accounts for."""
        return {*self.databases, *self.file_stores, *self.left_out}


def pack_key(project_id: int) -> str:
    """
    Return the key of a project's file.

    :param project_id: The project's id.
    :returns: The key.
    """
    return f"{KEY_PREFIX}:deboard:{project_id}"


def save_pack(project_id: int, pack: DeboardPack) -> None:
    """
    Save how far a project's file is.

    :param project_id: The project's id.
    :param pack: The file.
    """
    seconds = UNFINISHED_SECONDS if pack.is_unfinished else FINISHED_SECONDS
    redis().set(pack_key(project_id), pack.model_dump_json(), ex=seconds)


def pack_of(project_id: int) -> Optional[DeboardPack]:
    """
    Return a project's file.

    :param project_id: The project's id.
    :returns: The file, or None if there is none, or it expired.
    """
    saved = redis().get(pack_key(project_id))
    if saved is None:
        return None
    try:
        return DeboardPack.model_validate_json(saved)  # type: ignore[arg-type]
    except ValidationError:
        # another release of the platform wrote it. The person prepares the file again.
        logger.warning("project %s: its download can't be read", project_id)
        return None


def begin_pack(project_id: int) -> tuple[DeboardPack, bool]:
    """
    Begin a new file, unless a worker is making one.

    :param project_id: The project's id.
    :returns: The file, and whether it is a new one, which the caller queues.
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
    Remember that the person downloaded the file, for as long as the file is known.

    :param project_id: The project's id.
    :param pack: The file.
    """
    pack.is_downloaded = True
    # keepttl leaves the key's expiry as it is.
    redis().set(pack_key(project_id), pack.model_dump_json(), keepttl=True)
    app_deboard_downloaded.send(sender=mark_downloaded, project_id=project_id, pack_id=pack.pack_id)


def forget_pack(project_id: int) -> None:
    """
    Forget a project's file, e.g. once the app was removed.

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
