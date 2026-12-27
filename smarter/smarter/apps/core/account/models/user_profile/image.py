"""
The profile images of users: where an uploaded one is stored, and the one for a user who has none.

:attr:`~smarter.apps.core.account.models.user_profile.UserProfile.avatar_url` returns the image that represents a user
in the web console. It uses :data:`DEFAULT_PROFILE_IMAGE` for a user who has neither uploaded an image nor signed in
with a service that supplies one. :func:`profile_image_upload_to` gives an uploaded image its path.

Migration ``0006`` of the account app refers to ``profile_image_upload_to`` by its import path from the package, so the
package must continue to export it.
"""

import os
import uuid
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .model import UserProfile


DEFAULT_PROFILE_IMAGE = "images/avatars/default-profile.svg"
"""The static image of a user who has neither uploaded one nor signed in with a service that supplies one."""


def profile_image_upload_to(instance: "UserProfile", filename: str) -> str:
    """
    Return the storage path of an uploaded profile image.

    The file is renamed to a random uuid, and keeps only its extension. The image's public url therefore reveals nothing
    about the user or the original file, and a new image is never confused with an older one in a cache.

    :param instance: The UserProfile that the image belongs to.
    :param filename: The name of the uploaded file.
    :returns: The path within the default storage, e.g. ``account/profile_images/<uuid>.png``.
    """
    extension = os.path.splitext(filename)[1].lower()
    return f"account/profile_images/{uuid.uuid4().hex}{extension}"


__all__ = [
    "DEFAULT_PROFILE_IMAGE",
    "profile_image_upload_to",
]
