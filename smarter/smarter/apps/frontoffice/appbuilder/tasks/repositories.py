"""
The Celery task that generates a project's repository from smarter-cookiecutter, and saves its files with the project.

It runs when a project is created, so that App Builder has the project's guidance from the first message, and again when
the app gets its name, which the files mention.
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
"""How often a generation that failed is tried again, e.g. because GitHub couldn't be reached."""

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING])


def save_generated_files(project: AppProject, files: dict[str, str]) -> None:
    """
    Save a generated repository's files, and keep every file that was changed since an earlier generation.

    :param project: The project, locked.
    :param files: Each file's text, by its path.
    """
    created_at = project.created_at or timezone.now()
    existing = {file.path: file for file in AppFile.objects.filter(project=project)}
    new_files = []
    for path, content in files.items():
        file = existing.get(path)
        if file is None:
            # a new file is as old as the project, so that anything that a prompt writes replaces it.
            new_file = AppFile(
                project=project,
                path=path,
                content=content,
                generated_digest=content_digest(content),
                written_at=created_at,
            )
            new_files.append(new_file)
        elif file.is_as_generated and file.content != content:
            file.content = content
            file.generated_digest = content_digest(content)
            file.save()
    AppFile.objects.bulk_create(new_files)
    for path, file in existing.items():
        # e.g. the skill whose folder has the app's earlier name.
        if path not in files and file.is_as_generated:
            file.delete()


def generate_and_save(project: AppProject) -> int:
    """
    Generate a project's repository, and save its files.

    :param project: The project, as it was when the generation started.
    :returns: How many files the repository has, or 0 if the project was deleted or renamed meanwhile, so that nothing was
        saved.
    :raises cookiecutter.exceptions.CookiecutterException: If the template can't be read, or refuses an answer.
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
    Generate a project's repository, unless its manifests have settled what it is called.

    The resources' names start with a prefix that comes from the app's name, so a project that has both its repository and
    a manifest keeps the name that they were made with.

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
                # the picture shows the app's name.
                app_manifests_changed.send(sender=generate_app_repository, project_id=project_id, project=named)
        return False
    app_repository_initiated.send(sender=generate_app_repository, project_id=project_id)
    try:
        count = generate_and_save(project)
    except Exception as e:
        # Celery retries a task that a worker runs, but not one that is called as a function.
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
