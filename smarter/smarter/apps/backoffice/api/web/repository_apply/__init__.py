"""
The endpoints with which the web console's Apply page applies every manifest of a GitHub repository.

The page starts a run, then polls it, and shows each manifest's state:

- :mod:`~smarter.apps.backoffice.api.web.repository_apply.views` starts, lists and returns the runs;
- :mod:`~smarter.apps.backoffice.api.web.repository_apply.urls` mounts them at ``/api/web/repository-apply/``.

The work is done by a Celery task, :func:`smarter.apps.backoffice.api.tasks.repositories.apply_repository`.
"""
