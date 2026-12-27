"""
Storage of the static files in an S3 bucket behind a CDN.

It is used if ``SMARTER_PLATFORM_STATIC_FILES_ON_CDN`` is enabled. ``initialize_platform`` runs ``collectstatic`` in
each deployment, which uploads the files to ``static/`` in the bucket. Pages load them from the CDN, e.g. from
``https://cdn.platform.example.com/static/``.

**Browser caching.** The build output of the React apps under ``assets/`` has content hashes in its file names, and can
be cached for a year. All other files can be cached for an hour.

**Uploads.** ``collectstatic`` uploads only files whose content has changed (:mod:`smarter.lib.django.collectstatic`). A
change to :func:`cache_control` therefore affects an existing file only when its content next changes. Files are never
deleted, so that pages opened before a deployment can still load their scripts.

**Availability.** ``initialize_platform`` runs after the new pods have started, so a page must not refer to a file on
the CDN before it has been uploaded. :func:`mark_uploaded` records completed uploads, and :func:`is_uploaded` returns
whether a file is available.

See :doc:`ADR-035 </adr/035-single-page-app>` and :mod:`smarter.apps.core.platform.console.app`.
"""

import re

from cache_results import lazy_cache
from storages.backends.s3 import S3Storage

from smarter.lib import logging
from smarter.lib.cache.exceptions import CACHE_EXCEPTIONS
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__)

UPLOADED_CACHE_KEY_PREFIX = "smarter.lib.django.static_storage.uploaded:"
"""The prefix of the cache keys that record uploaded files, which is followed by the name of the file."""

STATIC_LOCATION = "static"
"""The folder of the static files in the bucket."""

HASHED_CACHE_CONTROL = "public, max-age=31536000, immutable"
"""The ``Cache-Control`` header of files that have a content hash in their name."""

DEFAULT_CACHE_CONTROL = "public, max-age=3600"
"""The ``Cache-Control`` header of all other static files."""

HASHED_ASSET = re.compile(r"^react/.+/assets/[^/]+-[A-Za-z0-9_-]{8,}\.[a-z0-9]+$")
"""Matches the build output of a React app, e.g. ``react/@smarter/console/assets/index-DlE53XQD.js``."""


def cache_control(name: str) -> str:
    """
    Return the ``Cache-Control`` header of a static file.

    :param name: The name of the file, relative to the root of the static files, e.g.
        ``react/@smarter/console/index.html``.
    :returns: :data:`HASHED_CACHE_CONTROL` if the name contains a content hash, otherwise :data:`DEFAULT_CACHE_CONTROL`.
    """
    if HASHED_ASSET.match(name):
        return HASHED_CACHE_CONTROL
    return DEFAULT_CACHE_CONTROL


class SmarterStaticFilesStorage(S3Storage):
    """
    A storage that uploads the static files to the S3 bucket of the CDN.

    It sets a suitable ``Cache-Control`` header for each file, see :func:`cache_control`. ``STORAGES["staticfiles"]``
    refers to this class if ``smarter_settings.platform_static_files_on_cdn`` is True. ``manage.py collectstatic`` then
    uploads the files, and ``{% static %}`` returns their URLs on the CDN.
    """

    location: str

    def get_object_parameters(self, name: str) -> SmarterDictType:
        """
        Return the parameters of the S3 object for a file, including its ``Cache-Control`` header.

        :param name: The name of the file, relative to the root of the static files.
        :returns: The parameters.
        """
        parameters = super().get_object_parameters(name)
        parameters["CacheControl"] = cache_control(name)
        return parameters

    def etags(self) -> dict[str, str]:
        """
        Return the ETags of all static files in the bucket.

        The bucket is listed with one request per 1,000 files. The ETag of a file that was uploaded in a single request
        is the MD5 hash of its content. boto3 uploads files of 8 MB or more in several parts, and the ETag of such a
        file never equals its hash.

        :returns: The ETags, keyed by the name of the file, relative to the root of the static files.
        """
        folder = f"{self.location.strip('/')}/"
        etags = {}
        for s3_object in self.bucket.objects.filter(Prefix=folder):
            name = s3_object.key.removeprefix(folder)
            # S3 returns the ETag inside double quotes.
            etags[name] = s3_object.e_tag.strip('"')
        return etags


def mark_uploaded(name: str) -> None:
    """
    Record that a static file is available in the bucket.

    Call it after ``collectstatic`` has uploaded all files. If the cache is unavailable, a warning is logged and nothing
    is recorded. :func:`is_uploaded` then queries the bucket.

    :param name: The name of the file, relative to the root of the static files.
    """
    try:
        lazy_cache.set(UPLOADED_CACHE_KEY_PREFIX + name, True, timeout=None)
    except CACHE_EXCEPTIONS as e:
        # one line, no traceback: Redis being away is an outage to report, not a bug to debug.
        logger.warning("the cache failed, not recording that %s is uploaded: %s", name, e)


def is_uploaded(name: str) -> bool:
    """
    Return whether a static file is available in the bucket.

    If :func:`mark_uploaded` hasn't recorded the file, or the cache has been cleared or is unavailable, the bucket is
    queried, and a positive result is recorded.

    :param name: The name of the file, relative to the root of the static files.
    :returns: True if the file is available. False if it isn't, or if the bucket can't be queried.
    """
    # pylint: disable=import-outside-toplevel
    from django.contrib.staticfiles.storage import staticfiles_storage

    try:
        recorded = lazy_cache.get(UPLOADED_CACHE_KEY_PREFIX + name)
    except CACHE_EXCEPTIONS as e:
        # one line, no traceback: Redis being away is an outage to report, not a bug to debug.
        logger.warning("the cache failed, asking the bucket for %s: %s", name, e)
        recorded = None
    if recorded:
        return True
    try:
        found = staticfiles_storage.exists(name)
    # pylint: disable=broad-except
    except Exception as e:
        logger.warning("could not ask the bucket for %s: %s", name, e)
        return False
    if found:
        mark_uploaded(name)
    return found


__all__ = [
    "DEFAULT_CACHE_CONTROL",
    "HASHED_CACHE_CONTROL",
    "STATIC_LOCATION",
    "SmarterStaticFilesStorage",
    "cache_control",
    "is_uploaded",
    "mark_uploaded",
]
