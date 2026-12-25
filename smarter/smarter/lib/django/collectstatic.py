"""
The upload of the static files to the CDN's bucket, which sends only the files whose content changed.

Django's ``collectstatic`` asks a remote storage about each file, with two requests per file, one file at a time, and
uploads every file that is newer than the bucket's copy. Each deployment's image is built from a new checkout, which
makes every file new, so it uploads them all. :class:`Command` lists the bucket once and compares each file's content
instead.

See :mod:`smarter.lib.django.static_storage`, whose storage it uploads to.
"""

import hashlib

from django.contrib.staticfiles.management.commands import collectstatic
from django.core.files.storage import Storage

from .static_storage import SmarterStaticFilesStorage


def content_md5(path: str, source_storage: Storage) -> str:
    """
    The MD5 hash of a file's content, which is also the ETag that S3 gives the file when it is uploaded.

    :param path: The file's path in its storage.
    :param source_storage: The storage that holds the file, e.g. an app's ``static`` folder.
    :returns: The hash, as 32 hexadecimal digits.
    """
    # the hash finds changed files; it protects nothing, which is what usedforsecurity=False says.
    digest = hashlib.md5(usedforsecurity=False)
    with source_storage.open(path) as source_file:
        for chunk in source_file.chunks():
            digest.update(chunk)
    return digest.hexdigest()


class Command(collectstatic.Command):
    """Django's ``collectstatic``, which compares files by their content when they go to the CDN's bucket."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.uploaded_etags: dict[str, str] | None = None

    def delete_file(self, path: str, prefixed_path: str, source_storage: Storage) -> bool:
        """
        Whether a file must be uploaded, which Django asks before it copies each file.

        A changed file isn't deleted from the bucket first, as Django would: its upload replaces it in one step, so
        browsers can load it throughout.

        :param path: The file's path in its source storage.
        :param prefixed_path: The file's name, relative to the static files' root.
        :param source_storage: The storage that holds the file.
        :returns: False if the bucket has the same content under that name, and True otherwise.
        """
        if not isinstance(self.storage, SmarterStaticFilesStorage):
            return super().delete_file(path, prefixed_path, source_storage)
        if self.uploaded_etags is None:
            self.uploaded_etags = self.storage.etags()
        uploaded_etag = self.uploaded_etags.get(prefixed_path)
        if uploaded_etag is None:
            return True
        if uploaded_etag != content_md5(path, source_storage):
            return True
        self.unmodified_files.append(prefixed_path)
        return False


__all__ = ["Command", "content_md5"]
