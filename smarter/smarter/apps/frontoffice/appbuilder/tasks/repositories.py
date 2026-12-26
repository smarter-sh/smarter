"""
Generating a repository: the Celery task that creates a project's first files.

App Builder follows the instructions in a project's ``CLAUDE.md`` and skills, so a new project needs these files as soon
as possible. Smarter generates them from a template, which the worker downloads.
:mod:`smarter.apps.frontoffice.appbuilder.repositories` explains the template.

**How it works**

:func:`generate_app_repository` runs when a project is created, and again when the app is named or renamed, because the
generated files include the name:

1. If the project already has both a repository and manifests, the task keeps the repository. The names of the app's
   resources start with a prefix that is derived from the app's name, and the manifests already use the prefix.
2. :func:`generate_and_save` generates the files. If the app was renamed in the meantime, :func:`generate_and_save`
   discards them, and a later task generates the files with the new name.
3. :func:`save_generated_files` saves the files. A file that was modified since an earlier generation keeps its text,
   and the template's new text is saved beside it, in ``AppFile.generated_content``.

If the generation fails, for example because GitHub is unreachable, Celery retries the task up to
:data:`MAXIMUM_RETRIES` times.
"""

from celery import current_task
from django.db import transaction
from django.utils import timezone

from smarter.apps.frontoffice.appbuilder.const import TASK_NAME_PREFIX
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppProject
from smarter.apps.frontoffice.appbuilder.models.app_file import content_digest
from smarter.apps.frontoffice.appbuilder.repositories import answers_of, generate_files
from smarter.apps.frontoffice.appbuilder.signals import (
    app_manifests_changed,
    app_repository_failed,
    app_repository_initiated,
    app_repository_succeeded,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

from .projects import QUEUE, lock_project

MAXIMUM_RETRIES = 3
"""The maximum number of times that a failed generation is retried, e.g. when GitHub is unreachable."""

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING])


def save_generated_files(project: AppProject, files: dict[str, str]) -> None:
    """
    Save the files of a generated repository, without overwriting files that were modified since an earlier generation.

    A modified file keeps its text, and the template's new text is saved beside it, because App Builder follows the
    template's ``CLAUDE.md`` and skills. Unmodified files that the new generation no longer contains are deleted.

    :param project: The project, whose row must be locked.
    :param files: The text of each file, by path.
    """
    created_at = project.created_at or timezone.now()
    existing = {file.path: file for file in AppFile.objects.filter(project=project)}
    new_files = []
    for path, content in files.items():
        file = existing.get(path)
        if file is None:
            # use the project's creation time, so that any version written by a prompt is later and replaces this one.
            new_file = AppFile(
                project=project,
                path=path,
                content=content,
                generated_digest=content_digest(content),
                written_at=created_at,
            )
            new_files.append(new_file)
        elif file.is_as_generated:
            if file.content != content:
                file.content = content
                file.generated_digest = content_digest(content)
                file.save()
        elif file.generated_content != content:
            file.generated_content = content
            file.save()
    AppFile.objects.bulk_create(new_files)
    for path, file in existing.items():
        # for example, the skill whose directory name contains the app's previous name.
        if path in files:
            continue
        if file.is_as_generated:
            file.delete()
        elif file.generated_content:
            # the file is the user's own now: the template no longer has it.
            file.generated_content = ""
            file.save()


def generate_and_save(project: AppProject) -> int:
    """
    Generate a project's repository and save its files.

    :param project: The project, as read before the generation started.
    :returns: The number of generated files, or 0 if nothing was saved because the project was deleted, or its template
        variables changed in the meantime, e.g. because it was renamed.
    :raises cookiecutter.exceptions.CookiecutterException: If the template cannot be retrieved, or rejects a value.
    """
    project_id = project.pk
    answers = answers_of(project)
    generated = generate_files(answers)
    with transaction.atomic():
        locked = lock_project(project_id)
        if locked is None:
            return 0
        if answers_of(locked) != answers:
            logger.debug("project %s was renamed meanwhile: a later task generates its repository", project_id)
            return 0
        save_generated_files(locked, generated)
        app_manifests_changed.send(sender=generate_and_save, project_id=project_id, project=locked)
    return len(generated)


@app.task(
    name=f"{TASK_NAME_PREFIX}.generate_app_repository",
    queue=QUEUE,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=MAXIMUM_RETRIES,
)
def generate_app_repository(project_id: int) -> bool:
    """
    Generate a project's repository, unless the project already has both a repository and manifests.

    The names of an app's resources start with a prefix that is derived from the app's name. Once a project has
    manifests, its repository therefore keeps the name with which they were written.

    :param project_id: The project's id.
    :returns: True if the files were saved.
    """
    project = AppProject.objects.select_related("user_profile__account").filter(pk=project_id).first()
    if project is None:
        logger.warning("project %s was deleted: no repository was generated", project_id)
        return False
    files = AppFile.objects.filter(project=project)
    is_generated = files.exclude(generated_digest="").exists()
    if is_generated and files.exclude(kind="").exists():
        logger.debug("project %s has manifests: its repository keeps its name", project_id)
        with transaction.atomic():
            named = lock_project(project_id)
            if named is not None:
                # regenerate the architecture diagram, which displays the app's name.
                app_manifests_changed.send(sender=generate_app_repository, project_id=project_id, project=named)
        return False
    app_repository_initiated.send(sender=generate_app_repository, project_id=project_id)
    try:
        count = generate_and_save(project)
    except Exception as e:
        # Celery retries a task only if a worker runs it, not if it is called directly as a function.
        request = current_task.request
        will_retry = not request.called_directly and request.retries < MAXIMUM_RETRIES
        app_repository_failed.send(
            sender=generate_app_repository,
            project_id=project_id,
            error=type(e).__name__,
            will_retry=will_retry,
        )
        raise
    app_repository_succeeded.send(sender=generate_app_repository, project_id=project_id, count=count)
    return count > 0


__all__ = ["generate_app_repository", "save_generated_files"]
