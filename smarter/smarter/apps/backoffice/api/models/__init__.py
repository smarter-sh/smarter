"""
The API app's models: the Apply page's batch applies of a GitHub repository.

- :class:`RepositoryApply` is one run: a user applies every manifest of a repository.
- :class:`RepositoryApplyManifest` is one manifest of a run, and what became of it.
- :class:`RepositoryApplyStatus` and :class:`RepositoryApplyManifestStatus` are their statuses.

The rest of the api stores nothing of its own: it reads and writes the other apps' models through their brokers.
"""

from .repository_apply import (
    REPOSITORY_APPLY_STALE_AFTER,
    RepositoryApply,
    RepositoryApplyManifest,
    RepositoryApplyManifestStatus,
    RepositoryApplyStatus,
)

__all__ = [
    "REPOSITORY_APPLY_STALE_AFTER",
    "RepositoryApply",
    "RepositoryApplyManifest",
    "RepositoryApplyManifestStatus",
    "RepositoryApplyStatus",
]
