"""
The static files' storage on the environment's S3 bucket, behind its CDN, while ``SMARTER_PLATFORM_STATIC_FILES_ON_CDN`` is on.

``collectstatic``, which ``initialize_platform`` runs on each deployment, uploads the files under ``static/``, and
pages load them from the CDN, e.g. ``https://cdn.platform.example.com/static/``. A React app's build output under
``assets/`` has content-hashed names, so a browser may keep it for a year; every other file, e.g. a Keen theme
asset that templates version with a query string, may be kept for an hour. ``collectstatic`` adds and replaces
files, and deletes none, so a page that a browser opened before a deployment keeps loading its scripts. It uploads
only the files whose content changed (:mod:`smarter.lib.django.collectstatic`), so a change to :func:`cache_control`
reaches a file that is already on the bucket when its content next changes.

``initialize_platform`` runs after a deployment's new pods start, so a new page must not point at the CDN before its
files are there: :func:`mark_uploaded` records a file once its upload is done, and :func:`is_uploaded` says whether
it is, from that record, or, after the cache was cleared, from the bucket itself.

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
"""The cache's record that a static file is on the CDN's bucket, followed by the file's name."""

STATIC_LOCATION = "static"
"""The folder of the bucket that holds the static files."""

HASHED_CACHE_CONTROL = "public, max-age=31536000, immutable"
"""Cache-Control of a file whose name changes with its content."""

DEFAULT_CACHE_CONTROL = "public, max-age=3600"
"""Cache-Control of any other static file."""

HASHED_ASSET = re.compile(r"^react/.+/assets/[^/]+-[A-Za-z0-9_-]{8,}\.[a-z0-9]+$")
"""A React app's build output, e.g. ``react/@smarter/console/assets/index-DlE53XQD.js``, whose name has its hash."""


def cache_control(name: str) -> str:
    """
    The Cache-Control header of a static file.

    :param name: The file's name, relative to the static files' root, e.g. ``react/@smarter/console/index.html``.
    :returns: A year, immutable, for a file whose name has its content's hash, and an hour otherwise.
    """
    if HASHED_ASSET.match(name):
        return HASHED_CACHE_CONTROL
    return DEFAULT_CACHE_CONTROL


class SmarterStaticFilesStorage(S3Storage):
    """The static files on the environment's S3 bucket, under ``static/``, each with its own Cache-Control."""

    location: str

    def get_object_parameters(self, name: str) -> SmarterDictType:
        """
        The S3 object's parameters: the storage's own, plus the file's Cache-Control.

        :param name: The file's name, relative to the static files' root.
        :returns: The parameters.
        """
        parameters = super().get_object_parameters(name)
        parameters["CacheControl"] = cache_control(name)
        return parameters

    def etags(self) -> dict[str, str]:
        """
        The ETag of every static file on the bucket, from a listing that takes one request per 1,000 files.

        S3's ETag is the MD5 hash of the file's content, for a file that was uploaded in one part. boto3 uploads a
        file of 8 MB or more in several parts, and its ETag is then never equal to a file's hash.

        :returns: The ETags, by the file's name, relative to the static files' root.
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
    Record that a static file is on the CDN's bucket, once ``collectstatic`` has uploaded every file.

    While the cache can't be written, e.g. during a Redis outage, nothing is recorded, and :func:`is_uploaded` asks
    the bucket instead.

    :param name: The file's name, relative to the static files' root.
    """
    try:
        lazy_cache.set(UPLOADED_CACHE_KEY_PREFIX + name, True, timeout=None)
    except CACHE_EXCEPTIONS as e:
        # one line, no traceback: Redis being away is an outage to report, not a bug to debug.
        logger.warning("the cache failed, not recording that %s is uploaded: %s", name, e)


def is_uploaded(name: str) -> bool:
    """
    Whether a static file is on the CDN's bucket.

    It is if :func:`mark_uploaded` recorded it, or, without that record, e.g. after the cache was cleared, if the
    bucket has it, which is then recorded. A record that can't be read, e.g. during a Redis outage, is treated as
    missing.

    :param name: The file's name, relative to the static files' root.
    :returns: True if it is there; False if it isn't, or if the bucket can't be asked.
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
