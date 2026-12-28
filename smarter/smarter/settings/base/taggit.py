"""
Settings of django-taggit, which adds tags to resources.

Tags come from the ``tags`` in the metadata of a manifest, and are used to organize and filter resources.
"""

TAGGIT_STRIP_UNICODE_WHEN_SLUGIFYING = True
"""Create the slugs of tags with ASCII characters only."""

TAGGIT_CASE_INSENSITIVE = True
"""
Whether taggit treats tags as case insensitive, e.g. "Tag" and "tag" as the same tag.

``DJANGO_TAGGIT_CASE_INSENSITIVE=false`` turns it off (see :mod:`smarter.settings.utils.overrides`).
"""
