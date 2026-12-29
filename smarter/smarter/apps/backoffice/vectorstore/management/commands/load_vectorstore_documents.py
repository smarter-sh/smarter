"""The ``load_vectorstore_documents`` command, which adds local files, e.g. a folder of PDFs, to a vectorstore."""

import os

from smarter.apps.backoffice.vectorstore.extract import EXTENSIONS
from smarter.apps.backoffice.vectorstore.models import (
    VectorstoreDocumentSource,
    VectorstoreMeta,
    VectorstoreStatus,
)
from smarter.apps.backoffice.vectorstore.service import VectorstoreService
from smarter.apps.backoffice.vectorstore.tasks import queue
from smarter.apps.core.account.caching import (
    get_cached_user_for_username,
    smarter_cached_objects,
)
from smarter.apps.core.account.models import UserProfile
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    Add a file, or every supported file in a folder and its subfolders, to a vectorstore, and load them.

    The supported files are PDF, text, Markdown, CSV, JSON, YAML and HTML. A file whose text is already in the
    vectorstore is skipped. The others are loaded by Celery, or by this command with ``--now``, once the vectorstore is
    ready.

    .. code-block:: console

        python manage.py load_vectorstore_documents --name example_knowledge_base --path /data/manuals
    """

    help = "Add a file, or a folder of files, e.g. PDFs, to a vectorstore, and load them."

    def add_arguments(self, parser):
        """
        Add the command's options: the vectorstore, the path, the owner, and whether to load now.

        :param parser: The command's argument parser.
        """
        parser.add_argument("--name", required=True, help="The vectorstore's name.")
        parser.add_argument("--path", required=True, help="A file, or a folder.")
        parser.add_argument(
            "--username", default=smarter_cached_objects.smarter_admin.username, help="The vectorstore's owner."
        )
        parser.add_argument("--now", action="store_true", help="Load them now, rather than with Celery.")

    @staticmethod
    def files(path: str) -> list[str]:
        """
        Return a file, or the supported files in a folder and its subfolders.

        :param path: The path of a file or a folder.
        :returns: The path itself for a file, whatever its type, or the sorted paths of the folder's files whose
            extension is supported.
        """
        if os.path.isfile(path):
            return [path]
        found = []
        for root, _, names in os.walk(path):
            for name in names:
                extension = os.path.splitext(name.lower())[1]
                if extension in EXTENSIONS:
                    found.append(os.path.join(root, name))
        return sorted(found)

    def handle(self, *args, **options):
        """
        Add each file to the vectorstore, and load it now, with ``--now``, or queue it to be loaded by Celery.

        A file that can't be read, or that is already in the vectorstore, is reported and skipped. While the vectorstore
        isn't ready, the files are added, and are loaded once its deploy is over.

        :param args: Not used.
        :param options: The command's options. See :meth:`add_arguments`.
        """
        self.handle_begin()
        user = get_cached_user_for_username(username=options["username"])
        user_profile = UserProfile.get_cached_object(user=user)  # type: ignore
        vectorstore = VectorstoreMeta.objects.filter(user_profile=user_profile, name=options["name"]).first()
        if vectorstore is None:
            self.handle_completed_failure(ValueError(options["name"]), f"Vectorstore {options['name']} not found.")
            return
        if vectorstore.status != VectorstoreStatus.READY:
            self.stdout.write(
                self.style.WARNING(f"{vectorstore.name} is {vectorstore.status}: deploy it to load them.")
            )
        service = VectorstoreService(vectorstore)
        for path in self.files(options["path"]):
            with open(path, "rb") as f:
                data = f.read()
            try:
                document, created = service.add_document(
                    name=os.path.basename(path), data=data, source=VectorstoreDocumentSource.FILE
                )
            except Exception as e:  # pylint: disable=broad-exception-caught
                self.stdout.write(self.style.ERROR(f"{path}: {e}"))
                continue
            if not created:
                self.stdout.write(f"{path}: already in {vectorstore.name}.")
                continue
            if options["now"] and vectorstore.status == VectorstoreStatus.READY:
                chunks = service.load_document(document)
                self.stdout.write(self.style.SUCCESS(f"{path}: loaded {chunks} chunks."))
                continue
            # queued only while the vectorstore is ready; otherwise it waits for the vectorstore's deploy.
            queued = queue.queue_load_vectorstore_document(document)
            if queued:
                self.stdout.write(self.style.SUCCESS(f"{path}: queued."))
            else:
                self.stdout.write(f"{path}: added.")
        self.handle_completed_success()
