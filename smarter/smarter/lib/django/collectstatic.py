"""
A ``collectstatic`` command that uploads only the files whose content has changed.

With remote storage, Django's ``collectstatic`` sends two requests per file, sequentially, and uploads every file that
is newer than the stored copy. Each deployment builds its image from a new checkout, so every file is newer, and all of
them would be uploaded. :class:`Command` lists the bucket once, and compares the content of the files instead.

The files are stored by :mod:`smarter.lib.django.static_storage`.
"""

import hashlib

from django.contrib.staticfiles.management.commands import collectstatic
from django.core.files.storage import Storage

from .static_storage import SmarterStaticFilesStorage


def content_md5(path: str, source_storage: Storage) -> str:
    """
    Return the MD5 hash of the content of a file.

    It equals the ETag that S3 assigns to the file when it is uploaded in a single request.

    :param path: The path of the file in its storage.
    :param source_storage: The storage that contains the file, e.g. the ``static`` folder of an app.
    :returns: The hash, as 32 hexadecimal digits.
    """
    # the hash finds changed files; it protects nothing, which is what usedforsecurity=False says.
    digest = hashlib.md5(usedforsecurity=False)
    with source_storage.open(path) as source_file:
        for chunk in source_file.chunks():
            digest.update(chunk)
    return digest.hexdigest()


class Command(collectstatic.Command):
    """Django's ``collectstatic`` command, which compares files by content when the destination is the CDN's bucket."""

    def __init__(self, *args, **kwargs):
        """
        Initialize the command, without reading the bucket's contents yet.

        :param args: The positional arguments of Django's command.
        :param kwargs: Its keyword arguments.
        """
        super().__init__(*args, **kwargs)
        self.uploaded_etags: dict[str, str] | None = None

    def delete_file(self, path: str, prefixed_path: str, source_storage: Storage) -> bool:
        """
        Return whether a file must be uploaded.

        Django calls this method before it copies each file. Unlike Django's implementation, it doesn't delete a changed
        file from the bucket. The upload replaces the file atomically, so it remains available to browsers.

        :param path: The path of the file in its source storage.
        :param prefixed_path: The name of the file, relative to the root of the static files.
        :param source_storage: The storage that contains the file.
        :returns: False if the bucket already contains the same content under that name, otherwise True.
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
