"""Django-taggit settings: how tags are slugified and compared."""

TAGGIT_STRIP_UNICODE_WHEN_SLUGIFYING = True
"""If True, strips unicode characters when slugifying tags."""

TAGGIT_CASE_INSENSITIVE = True
"""
Whether taggit treats tags as case insensitive, e.g. "Tag" and "tag" as the same tag.

``DJANGO_TAGGIT_CASE_INSENSITIVE=false`` turns it off (see :mod:`smarter.settings.utils.overrides`).
"""
