"""
Test harness for the mcpserver app.

The tests never contact GitHub or the blog. :class:`MCPServerTestBase` replaces The Smarter
Project's repositories, and its blog, with throwaway test repositories and a test blog,
whose names are unique to the test class, so that their indexes never collide with the real
indexes in the database. It indexes two of the repositories from ./data/repository-files.yaml,
leaves a third unindexed, and indexes the blog from ./data/blog-posts.yaml. The Celery tasks
that index a repository, and the blog, are replaced for every test.

.. note::

    **Experimental.** The MCPServer was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

import io
import os
import tarfile
from unittest import mock
from unittest.mock import MagicMock

from cache_results import lazy_cache

from smarter.apps.backoffice.mcpserver.models import RepositoryIndex
from smarter.apps.backoffice.mcpserver.protocol.caching import (
    invalidate_cached_tool_results,
)
from smarter.apps.backoffice.mcpserver.protocol.tools.public import RepositoryScope
from smarter.apps.backoffice.mcpserver.services.indexing.blog import (
    WORDPRESS_POSTS,
    WordPressPost,
    post_file,
    posts_fingerprint,
)
from smarter.apps.backoffice.mcpserver.services.indexing.github import (
    ArchiveFile,
    file_kind,
    store_files,
)
from smarter.apps.backoffice.mcpserver.services.repositories import (
    ProjectBlog,
    ProjectRepository,
)
from smarter.apps.backoffice.mcpserver.tasks import queue as mcpserver_queue
from smarter.apps.backoffice.mcpserver.tasks.queue import queue_indexing_key
from smarter.common.utils import get_readonly_yaml_file
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import QueuedTasksPatcher, queued_calls

HERE = os.path.abspath(os.path.dirname(__file__))
DATA_PATH = os.path.join(HERE, "data")

COMMIT_SHA = "0123456789abcdef0123456789abcdef01234567"
NEW_COMMIT_SHA = "fedcba9876543210fedcba9876543210fedcba98"
DOCS_URL = "https://docs.example.com/en/latest/"
BLOG_URL = "https://blog.example.com"
REPOSITORIES_PATCH = "smarter.apps.backoffice.mcpserver.services.repositories.SMARTER_PROJECT_REPOSITORIES"
BLOG_PATCH = "smarter.apps.backoffice.mcpserver.services.repositories.SMARTER_PROJECT_BLOG"
TOKEN = "ghp_" + "x" * 36
"""A fake GitHub classic personal access token, in GitHub's format."""


def repository_files() -> SmarterDictType:
    """Return the test repositories' files, from ./data/repository-files.yaml."""
    return get_readonly_yaml_file(os.path.join(DATA_PATH, "repository-files.yaml"))


def blog_posts() -> list[WordPressPost]:
    """Return the test blog's posts, from ./data/blog-posts.yaml."""
    return WORDPRESS_POSTS.validate_python(get_readonly_yaml_file(os.path.join(DATA_PATH, "blog-posts.yaml")))


def archive_files(files: list[SmarterDictType]) -> list[ArchiveFile]:
    """Return test files as the indexer's :class:`ArchiveFile`, without reading an archive."""
    result = []
    for file in files:
        content = file["content"]
        kind = file_kind(file["path"])
        assert kind is not None, file["path"]  # nosec B101: a test fixture
        title = content.splitlines()[0].lstrip("# ") if kind == "documentation" else ""
        result.append(
            ArchiveFile(
                path=file["path"],
                kind=kind,
                title=title,
                content=content,
                size=len(content.encode()),
                line_count=content.count("\n"),
            )
        )
    return result


def build_archive(repository_name: str, commit_sha: str, files: dict[str, bytes]) -> bytes:
    """
    Return a gzipped tar archive, like GitHub's codeload service returns.

    :param repository_name: The repository's name, for the archive's top-level folder.
    :param commit_sha: The commit, for the archive's top-level folder.
    :param files: The files' content, by path.
    :returns: The archive.
    """
    buffer = io.BytesIO()
    root = f"{repository_name}-{commit_sha}"
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        folder = tarfile.TarInfo(root)
        folder.type = tarfile.DIRTYPE
        tar.addfile(folder)
        for path, content in files.items():
            info = tarfile.TarInfo(f"{root}/{path}")
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


class TestMCPServerQueuedTasksMixin(SmarterTestBase):
    """
    Keep every mcpserver task from reaching a worker, for a whole test class (ADR-030, rule 10).

    Reading a repository that isn't indexed queues ``index_repository``, or ``index_blog``. Celery isn't eager in tests:
    unpatched, they run in a live worker, which calls the GitHub api. This mixin patches ``delay`` and ``apply_async`` on every task that
    :mod:`smarter.apps.backoffice.mcpserver.tasks.queue` holds, from ``setUpClass`` to ``tearDownClass``, with
    :class:`~smarter.lib.unittest.queued_tasks.QueuedTasksPatcher`. :attr:`mcpserver_tasks` holds a stand-in for
    each task, by its function's name, which :meth:`setUp` resets.

    List it last among a test class's bases, so that it comes just before :class:`SmarterTestBase`.
    """

    mcpserver_tasks: dict[str, MagicMock]
    _mcpserver_tasks_patcher: QueuedTasksPatcher

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._mcpserver_tasks_patcher = QueuedTasksPatcher(mcpserver_queue)
        cls.mcpserver_tasks = cls._mcpserver_tasks_patcher.start()

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls._mcpserver_tasks_patcher.stop()

    def setUp(self):
        """Forget the calls that the class's fixtures, or an earlier test, queued."""
        super().setUp()
        self.forget_mcpserver_tasks()

    def forget_mcpserver_tasks(self) -> None:
        """Forget every call recorded so far."""
        self._mcpserver_tasks_patcher.forget()

    def mcpserver_calls(self, name: str) -> list[SmarterDictType]:
        """
        Return the keyword arguments of each time a task was queued, whether with ``delay`` or ``apply_async``.

        :param name: The task's function's name, e.g. ``index_repository``.
        :returns: The arguments of each call, in order.
        """
        calls = queued_calls(self.mcpserver_tasks[name])
        return calls


class MCPServerTestBase(TestMCPServerQueuedTasksMixin):
    """
    Base class for the mcpserver app's tests.

    - ``docs_repository``: a repository with published documentation, indexed at :data:`COMMIT_SHA`.
    - ``code_repository``: a repository without published documentation, indexed at :data:`COMMIT_SHA`.
    - ``unindexed_repository``: a repository that is not indexed.

    - ``blog``: a blog, whose posts are indexed.

    ``mock_index_task`` replaces the Celery task that indexes a repository, and
    ``mock_index_blog_task`` the one that indexes the blog. Each test starts a new index
    generation, so that it sees none of the cached tool results of the tests before it.
    """

    docs_repository: ProjectRepository
    code_repository: ProjectRepository
    unindexed_repository: ProjectRepository
    repositories: tuple[ProjectRepository, ...]
    docs_index: RepositoryIndex
    code_index: RepositoryIndex
    blog: ProjectBlog
    blog_index: RepositoryIndex
    repositories_patcher: "mock._patch[tuple[ProjectRepository, ...]]"
    blog_patcher: "mock._patch[ProjectBlog]"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        suffix = cls.hash_suffix.lower()
        cls.docs_repository = ProjectRepository(
            name=f"test-mcpserver-docs-{suffix}",
            title="the test platform",
            description="The test platform, and its documentation.",
            docs_root="docs/source",
            docs_url=DOCS_URL,
        )
        cls.code_repository = ProjectRepository(
            name=f"test-mcpserver-code-{suffix}", title="the test cli", description="The test command-line interface."
        )
        cls.unindexed_repository = ProjectRepository(
            name=f"test-mcpserver-unindexed-{suffix}", title="the test sdk", description="A test sdk."
        )
        cls.repositories = (cls.docs_repository, cls.code_repository, cls.unindexed_repository)
        cls.blog = ProjectBlog(
            name=f"test-mcpserver-blog-{suffix}", title="the test blog", description="The test blog.", url=BLOG_URL
        )
        cls.repositories_patcher = mock.patch(REPOSITORIES_PATCH, cls.repositories)
        cls.repositories_patcher.start()
        cls.blog_patcher = mock.patch(BLOG_PATCH, cls.blog)
        cls.blog_patcher.start()
        files = repository_files()
        cls.docs_index = cls.build_index(cls.docs_repository, files["docs"])
        cls.code_index = cls.build_index(cls.code_repository, files["code"])
        posts = blog_posts()
        blog_index, _ = RepositoryIndex.objects.get_or_create(repository=cls.blog.name)
        cls.blog_index = store_files(
            blog_index, posts_fingerprint(posts), [post_file(cls.blog, post) for post in posts]
        )

    @classmethod
    def tearDownClass(cls):
        try:
            RepositoryIndex.objects.filter(
                repository__in=[repository.name for repository in cls.repositories] + [cls.blog.name]
            ).delete()
        finally:
            cls.blog_patcher.stop()
            cls.repositories_patcher.stop()
            super().tearDownClass()

    @classmethod
    def build_index(cls, repository: ProjectRepository, files: list[SmarterDictType]) -> RepositoryIndex:
        """Index a test repository's files, at :data:`COMMIT_SHA`."""
        index, _ = RepositoryIndex.objects.get_or_create(repository=repository.name)
        return store_files(index, COMMIT_SHA, archive_files(files))

    def single(self, repository=None) -> RepositoryScope:
        """Return the scope of the public endpoint of one repository, by default the docs repository."""
        repository = repository or self.docs_repository
        return RepositoryScope(repository=repository, repositories=(repository,))

    def all(self) -> RepositoryScope:
        """Return the scope of the MCP server of all of the test repositories."""
        return RepositoryScope(repository=None, repositories=self.repositories)

    def setUp(self):
        super().setUp()
        # the stand-ins of TestMCPServerQueuedTasksMixin, by the names that the tests use.
        self.mock_index_task = self.mcpserver_tasks["index_repository"]
        self.mock_index_blog_task = self.mcpserver_tasks["index_blog"]
        for name in [repository.name for repository in self.repositories] + [self.blog.name]:
            lazy_cache.delete(queue_indexing_key(name))
        # tests change the indexes without indexing them, so no test sees another's cached tool results.
        invalidate_cached_tool_results()
