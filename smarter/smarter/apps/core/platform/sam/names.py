"""
The name by which users know a resource, for a message or a list.

It is in the platform app so that every core app can use it: the account app's list api and the SAM engine both name the
resources that depend on another one.
"""

from typing import Optional

from django.db import models


def dependent_name(instance: models.Model) -> Optional[str]:
    """
    Return the name by which users know a resource.

    It is the resource's ``name``. An Extension, which has no name, has its slug, e.g. ``weather``, which is how its
    manifest and the extension registry identify it.

    :param instance: The resource's Django ORM instance.
    :returns: The name, or None if the resource has neither a name nor a slug.
    """
    name = getattr(instance, "name", None)
    if name:
        return name
    slug = getattr(instance, "slug", None)
    if slug:
        return slug
    return None


__all__ = [
    "dependent_name",
]
