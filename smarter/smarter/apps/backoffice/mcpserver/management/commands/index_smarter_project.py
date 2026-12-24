"""
The ``index_smarter_project`` management command: index The Smarter Project's repositories and blog.

The MCPServer's public endpoint searches an index of each repository's files, and of the blog's
posts. This command brings those indexes up to date, either in the foreground, which shows
each outcome, or by queueing the Celery tasks of :mod:`smarter.apps.backoffice.mcpserver.tasks`, which is
how ``manage.py initialize_platform`` runs it.

.. note::

    **Experimental.** The MCPServer was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

from typing import Optional

from smarter.apps.backoffice.mcpserver.services.indexing.blog import index_blog
from smarter.apps.backoffice.mcpserver.services.indexing.github import index_repository
from smarter.apps.backoffice.mcpserver.services.repositories import repository_names
from smarter.apps.backoffice.mcpserver.tasks.queue import (
    queue_index_blog,
    queue_index_repositories,
    queue_index_repository,
)
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    Django manage.py index_smarter_project command.

    Brings the index of each of The Smarter Project's repositories up to date with its
    branch, and the index of its blog up to date with its published posts. A repository
    whose branch has not moved since it was indexed, or a blog whose posts have not changed,
    is skipped, unless ``--force`` is given. ``--repository`` indexes only the named
    repositories, and ``--blog`` only the blog. With ``--queue``, the repositories are indexed by the Celery
    worker instead, which is how ``manage.py initialize_platform`` runs it.

    A repository that cannot be indexed is reported as a warning, and the command still
    succeeds: the failure is recorded in the index's ``error``, and the previous index, if any,
    is still searched.

    **Side effects:** requests to the GitHub api and the blog, and the replacement of the
    indexed files in the database. With ``--queue``, Celery tasks are queued instead.

    **Example usage**::

        python manage.py index_smarter_project
        python manage.py index_smarter_project --repository smarter-cli --force
        python manage.py index_smarter_project --blog
        python manage.py index_smarter_project --queue
    """

    help = "Index The Smarter Project's GitHub repositories, and its blog, for the MCPServer's public endpoint."

    def add_arguments(self, parser):
        """
        Add the command's options: ``--repository``, ``--blog``, ``--force`` and ``--queue``.

        :param parser: The command's argument parser.
        """
        parser.add_argument(
            "--repository",
            action="append",
            choices=repository_names(),
            help="A repository to index. May be repeated. Defaults to every repository.",
        )
        parser.add_argument("--blog", action="store_true", help="Index the blog. Without --repository, only the blog.")
        parser.add_argument("--force", action="store_true", help="Index even if the latest commit is already indexed.")
        parser.add_argument("--queue", action="store_true", help="Queue the indexing for the Celery worker.")

    def handle(self, *args, **options):
        """
        Index the repositories and the blog that the options name, or queue their indexing.

        Without ``--repository`` or ``--blog``, every repository and the blog are indexed. With
        ``--queue`` and neither of them, one :func:`~smarter.apps.backoffice.mcpserver.tasks.indexing.index_repositories`
        task is queued, which queues the others.

        :param args: Unused.
        :param options: The parsed options.
        """
        self.handle_begin()
        force = options["force"]
        requested_names = options["repository"]
        wants_blog = options["blog"]
        only_blog = wants_blog and not requested_names
        names = self._repository_names_to_index(requested_names, only_blog)
        include_blog = wants_blog or not requested_names

        if options["queue"]:
            queue_each = bool(requested_names or only_blog)
            self._queue_indexing(names, queue_each=queue_each, include_blog=include_blog, force=force)
            self.handle_completed_success()
            return

        self._index_now(names, include_blog=include_blog, force=force)
        self.handle_completed_success()

    @staticmethod
    def _repository_names_to_index(requested_names: Optional[list[str]], only_blog: bool) -> list[str]:
        """
        Return the names of the repositories to index.

        :param requested_names: The repositories that ``--repository`` names, or None.
        :param only_blog: True if only the blog is indexed.
        :returns: No repository when only the blog is indexed, the requested repositories, or every repository.
        """
        if only_blog:
            return []
        if requested_names:
            return requested_names
        return repository_names()

    def _queue_indexing(self, names: list[str], queue_each: bool, include_blog: bool, force: bool) -> None:
        """
        Queue the indexing of the repositories and the blog for the Celery worker, and say what was queued.

        :param names: The repositories to index.
        :param queue_each: True to queue one task per repository and one for the blog; False to queue one
            task that queues the others.
        :param include_blog: True if the blog is indexed.
        :param force: True to index even if the latest commit is already indexed.
        """
        if queue_each:
            for name in names:
                queue_index_repository(name, force=force)
            if include_blog:
                queue_index_blog(force=force)
        else:
            queue_index_repositories(force=force)
        queued = list(names)
        if include_blog:
            queued.append("the blog")
        self.stdout.write(f"Queued the indexing of {', '.join(queued)}.")

    def _index_now(self, names: list[str], include_blog: bool, force: bool) -> None:
        """
        Index the blog and the repositories in the foreground, and write each outcome.

        :param names: The repositories to index.
        :param include_blog: True if the blog is indexed.
        :param force: True to index even if the latest commit is already indexed.
        """
        failed = []
        if include_blog:
            index = index_blog(force=force)
            if index.error:
                failed.append(index.repository)
                self.stdout.write(self.style.WARNING(f"{index.repository}: {index.status}, {index.error}"))
            else:
                self.stdout.write(f"{index.repository}: {index.status}, {index.file_count} posts.")
        for name in names:
            index = index_repository(name, force=force)
            if index.error:
                failed.append(name)
                self.stdout.write(self.style.WARNING(f"{name}: {index.status}, {index.error}"))
            else:
                self.stdout.write(f"{name}: {index.status} at {index.commit_sha}, {index.file_count} files.")
        if failed:
            self.stdout.write(self.style.WARNING(f"Could not be indexed: {', '.join(failed)}."))
