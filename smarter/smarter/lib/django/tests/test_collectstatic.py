"""Test the upload of the changed static files to the CDN's bucket: :mod:`smarter.lib.django.collectstatic`."""

import hashlib
import os
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, PropertyMock, patch

from django.core.files.storage import FileSystemStorage
from django.core.management import call_command

from smarter.lib.django import collectstatic
from smarter.lib.django.static_storage import SmarterStaticFilesStorage
from smarter.lib.unittest.base_classes import SmarterTestBase


def etag(content: bytes) -> str:
    """The ETag that S3 returns for a file of this content, in its double quotes."""
    digest = hashlib.md5(content, usedforsecurity=False).hexdigest()
    return f'"{digest}"'


class TestCollectstatic(SmarterTestBase):
    """Run the command from a folder of static files to a stand-in for the bucket."""

    def setUp(self):
        super().setUp()
        # pylint: disable=consider-using-with
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.source = FileSystemStorage(location=folder.name)
        finder = MagicMock()
        finder.list.side_effect = lambda ignore: [(name, self.source) for name in self.names()]
        finders = patch("django.contrib.staticfiles.management.commands.collectstatic.get_finders")
        finders.start().side_effect = lambda: [finder]
        self.addCleanup(finders.stop)

        # every request to S3 goes through this stand-in: nothing reaches a real bucket.
        self.connection = MagicMock()
        connection = patch.object(
            SmarterStaticFilesStorage, "connection", new_callable=PropertyMock, return_value=self.connection
        )
        connection.start()
        self.addCleanup(connection.stop)
        self.bucket = self.connection.Bucket.return_value
        self.bucket.objects.filter.return_value = []

    def on_the_bucket(self, etags: dict[str, str]) -> None:
        """Have the bucket's listing return these ETags, by the key of their file."""
        self.bucket.objects.filter.return_value = [MagicMock(key=key, e_tag=value) for key, value in etags.items()]

    def names(self) -> list[str]:
        """The names of the folder's files."""
        return sorted(path.relative_to(self.folder).as_posix() for path in self.folder.rglob("*") if path.is_file())

    def write(self, name: str, content: bytes) -> None:
        """Write a static file, dated in the future, as a new checkout's file is newer than the bucket's."""
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        os.utime(path, (4102444800, 4102444800))

    def collect(self) -> collectstatic.Command:
        """Run the command, and return it, with its lists of files."""
        command = collectstatic.Command()
        command.storage = SmarterStaticFilesStorage(bucket_name="platform.example.com", location="static")
        call_command(command, interactive=False, verbosity=0)
        return command

    def test_uploads_only_new_and_changed_files(self):
        """A file with the bucket's content stays, however new it is; one listing answers for every file."""
        self.write("css/same.css", b"same")
        self.write("js/changed.js", b"after")
        self.write("js/new.js", b"new")
        self.on_the_bucket({"static/css/same.css": etag(b"same"), "static/js/changed.js": etag(b"before")})
        command = self.collect()
        self.assertEqual(command.unmodified_files, ["css/same.css"])
        self.assertEqual(command.copied_files, ["js/changed.js", "js/new.js"])
        self.bucket.objects.filter.assert_called_once_with(Prefix="static/")
        uploaded = [call.args[0] for call in self.bucket.Object.call_args_list]
        self.assertEqual(uploaded, ["static/js/changed.js", "static/js/new.js"])
        # a changed file is replaced, not deleted first, and no file is asked about on its own.
        self.bucket.Object.return_value.delete.assert_not_called()
        self.connection.meta.client.head_object.assert_not_called()

    def test_uploads_every_file_to_an_empty_bucket(self):
        """A new environment's first deployment uploads everything."""
        self.write("a.css", b"a")
        self.write("b.css", b"b")
        command = self.collect()
        self.assertEqual(command.copied_files, ["a.css", "b.css"])
        self.assertEqual(command.unmodified_files, [])

    def test_a_file_uploaded_in_parts_is_uploaded_again(self):
        """The ETag of an upload in several parts isn't the content's hash, so the file counts as changed."""
        self.write("large.bin", b"large")
        content_etag = etag(b"large").strip('"')
        self.on_the_bucket({"static/large.bin": f'"{content_etag}-2"'})
        self.assertEqual(self.collect().copied_files, ["large.bin"])

    def test_another_storage_is_compared_as_django_does(self):
        """A local folder has no ETags: Django's own comparison decides."""
        self.write("a.css", b"a")
        with tempfile.TemporaryDirectory() as destination:
            command = collectstatic.Command()
            command.storage = FileSystemStorage(location=destination)
            call_command(command, interactive=False, verbosity=0)
            self.assertEqual((Path(destination) / "a.css").read_bytes(), b"a")
        self.assertEqual(command.copied_files, ["a.css"])
