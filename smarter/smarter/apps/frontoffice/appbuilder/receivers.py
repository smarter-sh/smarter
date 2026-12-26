"""
The audit log: how Smarter records what happened to each app, and starts the work that follows from it.

App Builder sends a Django signal for every event in the life of an app, such as a saved file or an applied manifest.
``receivers.py`` has one receiver for each signal in :mod:`~smarter.apps.frontoffice.appbuilder.signals`, and nearly
every receiver writes a log entry. An operator who investigates a problem can therefore reconstruct what happened to an
app, and in which order.

**How to read the log**

The message of each entry begins with the app's id. To read the history of app 42, search the log for ``app 42:``. For
example, after a user creates an app and App Builder writes the first manifest, the log contains these messages:

.. code-block:: text

   app 42: created
   app 42: generating its repository from smarter-cookiecutter
   app 42: generated its repository, 38 files
   app 42: its conversation started, session 1077
   app 42: wrote a valid LLMClient manifest
   app 42: drew its architecture
   app 42: saved file 5120

Two other apps log parts of the same history. The Orchestrator logs the activity of each LLMClient of the team, by the
id of the run, which :func:`app_team_started_receiver` logs beside the app's id. The prompt app logs each tool call.

**What the receivers do besides logging**

- :func:`app_created_receiver` and :func:`app_renamed_receiver` queue the Celery task that generates the app's
  repository.
- :func:`app_manifests_changed_receiver` redraws the app's architecture diagram.

**Privacy**

What a user builds is private. The receivers log only ids, kinds, counts and statuses. They never log a name, a path, a
command, the value of a Secret, or the message of an exception, which may quote any of these.
"""

# pylint: disable=W0613

from django.dispatch import receiver

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .architecture.drawing import save_architecture
from .models import AppProject
from .signals import (
    app_apply_failed,
    app_apply_initiated,
    app_apply_recorded,
    app_apply_refused,
    app_apply_succeeded,
    app_architecture_drawn,
    app_builder_initialization_failed,
    app_builder_initialization_initiated,
    app_builder_initialization_succeeded,
    app_created,
    app_database_script_approved,
    app_deboard_downloaded,
    app_deboard_failed,
    app_deboard_initiated,
    app_deboard_succeeded,
    app_deleted,
    app_file_deleted,
    app_file_saved,
    app_folder_changed,
    app_folder_conflicted,
    app_folder_connected,
    app_folder_disconnected,
    app_folder_operation_failed,
    app_folder_operation_initiated,
    app_folder_operation_succeeded,
    app_folder_refused,
    app_folder_synced,
    app_git_failed,
    app_git_initiated,
    app_git_succeeded,
    app_manifest_applied,
    app_manifest_apply_failed,
    app_manifest_refused,
    app_manifest_validated,
    app_manifests_changed,
    app_record_saved,
    app_record_withdrawn,
    app_removal_failed,
    app_removal_initiated,
    app_removal_succeeded,
    app_renamed,
    app_repository_failed,
    app_repository_initiated,
    app_repository_succeeded,
    app_secret_requested,
    app_secret_saved,
    app_session_forgotten,
    app_session_started,
    app_team_answered,
    app_team_cancelled,
    app_team_refused,
    app_team_started,
)
from .tasks.queue import queue_generate_app_repository

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])


@receiver(app_created, dispatch_uid="app_builder_app_created")
def app_created_receiver(sender, project_id: int, **kwargs):
    """
    Log that an app was created, and queue the generation of its repository.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: created", project_id)
    queue_generate_app_repository(project_id)


@receiver(app_renamed, dispatch_uid="app_builder_app_renamed")
def app_renamed_receiver(sender, project_id: int, **kwargs):
    """
    Log that an app was renamed, and queue the regeneration of its repository, whose files include the name.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: renamed or described", project_id)
    queue_generate_app_repository(project_id)


@receiver(app_deleted, dispatch_uid="app_builder_app_deleted")
def app_deleted_receiver(sender, project_id: int, **kwargs):
    """
    Log that an app was deleted.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: deleted", project_id)


@receiver(app_session_started, dispatch_uid="app_builder_app_session_started")
def app_session_started_receiver(sender, project_id: int, prompt_id: int, **kwargs):
    """
    Log that an app's chat session was created.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param prompt_id: The id of the chat session.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: its conversation started, session %s", project_id, prompt_id)


@receiver(app_session_forgotten, dispatch_uid="app_builder_app_session_forgotten")
def app_session_forgotten_receiver(sender, project_id: int, prompt_id: int, **kwargs):
    """
    Log that an app's conversation was deleted.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param prompt_id: The id of the chat session.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: its conversation, session %s, was deleted", project_id, prompt_id)


@receiver(app_repository_initiated, dispatch_uid="app_builder_app_repository_initiated")
def app_repository_initiated_receiver(sender, project_id: int, **kwargs):
    """
    Log that a worker has begun to generate an app's repository.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: generating its repository from smarter-cookiecutter", project_id)


@receiver(app_repository_succeeded, dispatch_uid="app_builder_app_repository_succeeded")
def app_repository_succeeded_receiver(sender, project_id: int, count: int, **kwargs):
    """
    Log that an app's repository was generated.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param count: The number of files in the repository.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: generated its repository, %s files", project_id, count)


@receiver(app_repository_failed, dispatch_uid="app_builder_app_repository_failed")
def app_repository_failed_receiver(sender, project_id: int, error: str, will_retry: bool, **kwargs):
    """
    Log that an app's repository could not be generated.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param error: The name of the exception's class.
    :param will_retry: True if Celery will retry the task.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.warning("app %s: its repository couldn't be generated (%s), will retry: %s", project_id, error, will_retry)


@receiver(app_file_saved, dispatch_uid="app_builder_app_file_saved")
def app_file_saved_receiver(sender, project_id: int, file_id: int, **kwargs):
    """
    Log that a file was saved.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param file_id: The id of the file.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: saved file %s", project_id, file_id)


@receiver(app_file_deleted, dispatch_uid="app_builder_app_file_deleted")
def app_file_deleted_receiver(sender, project_id: int, file_id: int, **kwargs):
    """
    Log that a file was deleted.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param file_id: The id of the file.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: deleted file %s", project_id, file_id)


@receiver(app_manifests_changed, dispatch_uid="app_builder_app_manifests_changed")
def app_manifests_changed_receiver(sender, project: AppProject, **kwargs):
    """
    Redraw the app's architecture diagram.

    It runs within the transaction that changed the manifests, so the diagram in the repository is always current.

    :param sender: The sender of the signal.
    :param project: The app, whose database row is locked by the current transaction.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    save_architecture(project)


@receiver(app_architecture_drawn, dispatch_uid="app_builder_app_architecture_drawn")
def app_architecture_drawn_receiver(sender, project_id: int, **kwargs):
    """
    Log that an app's architecture diagram changed.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: drew its architecture", project_id)


@receiver(app_manifest_validated, dispatch_uid="app_builder_app_manifest_validated")
def app_manifest_validated_receiver(sender, project_id: int, kind: str, **kwargs):
    """
    Log that a manifest passed validation.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param kind: The SAM kind of the manifest, or the kind of record.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: wrote a valid %s manifest", project_id, kind)


@receiver(app_manifest_refused, dispatch_uid="app_builder_app_manifest_refused")
def app_manifest_refused_receiver(sender, project_id: int, **kwargs):
    """
    Log that a manifest failed validation, without the reason, which may quote the manifest.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: a manifest isn't valid, so App Builder corrects it", project_id)


@receiver(app_apply_initiated, dispatch_uid="app_builder_app_apply_initiated")
def app_apply_initiated_receiver(sender, project_id: int, count: int, **kwargs):
    """
    Log the start of an apply operation.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param count: The number of manifests to apply.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: applying %s manifests", project_id, count)


@receiver(app_apply_succeeded, dispatch_uid="app_builder_app_apply_succeeded")
def app_apply_succeeded_receiver(sender, project_id: int, count: int, **kwargs):
    """
    Log that every manifest of an apply operation was applied.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param count: The number of manifests applied.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: applied all %s manifests", project_id, count)


@receiver(app_apply_failed, dispatch_uid="app_builder_app_apply_failed")
def app_apply_failed_receiver(sender, project_id: int, count: int, **kwargs):
    """
    Log that an apply operation failed for one or more manifests.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param count: The number of manifests that were not applied.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.warning("app %s: %s manifests weren't applied", project_id, count)


@receiver(app_apply_refused, dispatch_uid="app_builder_app_apply_refused")
def app_apply_refused_receiver(sender, project_id: int, **kwargs):
    """
    Log that an apply operation was rejected before any manifest was applied.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.warning("app %s: nothing was applied, because its manifests can't be", project_id)


@receiver(app_manifest_applied, dispatch_uid="app_builder_app_manifest_applied")
def app_manifest_applied_receiver(sender, project_id: int, kind: str, **kwargs):
    """
    Log that a manifest was applied.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param kind: The SAM kind of the manifest, or the kind of record.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: applied its %s manifest", project_id, kind)


@receiver(app_manifest_apply_failed, dispatch_uid="app_builder_app_manifest_apply_failed")
def app_manifest_apply_failed_receiver(sender, project_id: int, kind: str, **kwargs):
    """
    Log that a manifest failed to apply, without the reason, which may quote the manifest.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param kind: The SAM kind of the manifest, or the kind of record.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.warning("app %s: its %s manifest wasn't applied", project_id, kind)


@receiver(app_apply_recorded, dispatch_uid="app_builder_app_apply_recorded")
def app_apply_recorded_receiver(sender, project_id: int, file_id: int, is_applied: bool, **kwargs):
    """
    Log that the outcome of applying a manifest was saved.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param file_id: The id of the manifest's file.
    :param is_applied: True if the manifest was applied successfully.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.debug("app %s: recorded the apply of file %s, applied: %s", project_id, file_id, is_applied)


@receiver(app_secret_requested, dispatch_uid="app_builder_app_secret_requested")
def app_secret_requested_receiver(sender, project_id: int, **kwargs):
    """
    Log that App Builder requested a Secret.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: asked the person for a Secret", project_id)


@receiver(app_secret_saved, dispatch_uid="app_builder_app_secret_saved")
def app_secret_saved_receiver(sender, project_id: int, secret_id: int, **kwargs):
    """
    Log that the user saved the value of a Secret, identified only by its id.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param secret_id: The id of the Secret.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: saved Secret %s", project_id, secret_id)


@receiver(app_record_saved, dispatch_uid="app_builder_app_record_saved")
def app_record_saved_receiver(sender, project_id: int, kind: str, **kwargs):
    """
    Log that a requirement, decision or note was saved, without its content.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param kind: The SAM kind of the manifest, or the kind of record.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: noted a %s", project_id, kind)


@receiver(app_record_withdrawn, dispatch_uid="app_builder_app_record_withdrawn")
def app_record_withdrawn_receiver(sender, project_id: int, **kwargs):
    """
    Log that a requirement, decision or note was withdrawn.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: withdrew a note", project_id)


@receiver(app_folder_connected, dispatch_uid="app_builder_app_folder_connected")
def app_folder_connected_receiver(sender, project_id: int, is_new: bool, **kwargs):
    """
    Log that a local folder was connected.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param is_new: True if this is not the folder that the app was last connected to.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: a folder is connected, new: %s", project_id, is_new)


@receiver(app_folder_refused, dispatch_uid="app_builder_app_folder_refused")
def app_folder_refused_receiver(sender, project_id: int, **kwargs):
    """
    Log that the connection of a local folder was rejected.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.warning("app %s: a folder was refused, because its cli has another contract version", project_id)


@receiver(app_folder_disconnected, dispatch_uid="app_builder_app_folder_disconnected")
def app_folder_disconnected_receiver(sender, project_id: int, **kwargs):
    """
    Log that a local folder was disconnected.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: its folder is disconnected", project_id)


@receiver(app_folder_synced, dispatch_uid="app_builder_app_folder_synced")
def app_folder_synced_receiver(sender, project_id: int, received: int, sent: int, **kwargs):
    """
    Log the number of files synchronized between a local folder and its app.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param received: The number of files copied from the folder to the app.
    :param sent: The number of files copied from the app to the folder.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: received %s files from its folder, and sent %s", project_id, received, sent)


@receiver(app_folder_changed, dispatch_uid="app_builder_app_folder_changed")
def app_folder_changed_receiver(sender, project_id: int, **kwargs):
    """
    Log, at DEBUG, that the state of the connected folder changed.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.debug("app %s: its folder's state changed", project_id)


@receiver(app_folder_conflicted, dispatch_uid="app_builder_app_folder_conflicted")
def app_folder_conflicted_receiver(sender, project_id: int, count: int, **kwargs):
    """
    Log that files changed in both the local folder and the app.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param count: The number of files in conflict.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.warning("app %s: %s files changed both here and in its folder", project_id, count)


@receiver(app_folder_operation_initiated, dispatch_uid="app_builder_app_folder_operation_initiated")
def app_folder_operation_initiated_receiver(sender, project_id: int, operation_id: str, kind: str, **kwargs):
    """
    Log the start of an operation in the local folder, without its command or path.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param operation_id: The id of the operation.
    :param kind: The type of operation.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: operation %s in its folder started, %s", project_id, operation_id, kind)


@receiver(app_folder_operation_succeeded, dispatch_uid="app_builder_app_folder_operation_succeeded")
def app_folder_operation_succeeded_receiver(sender, project_id: int, operation_id: str, kind: str, **kwargs):
    """
    Log that an operation in the local folder succeeded.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param operation_id: The id of the operation.
    :param kind: The type of operation.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: operation %s in its folder succeeded, %s", project_id, operation_id, kind)


@receiver(app_folder_operation_failed, dispatch_uid="app_builder_app_folder_operation_failed")
def app_folder_operation_failed_receiver(sender, project_id: int, operation_id: str, kind: str, status: str, **kwargs):
    """
    Log that an operation in the local folder failed or was not performed.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param operation_id: The id of the operation.
    :param kind: The type of operation.
    :param status: The operation's final status, e.g. ``denied``.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.warning("app %s: operation %s in its folder failed, %s: %s", project_id, operation_id, kind, status)


@receiver(app_git_initiated, dispatch_uid="app_builder_app_git_initiated")
def app_git_initiated_receiver(sender, project_id: int, command: str, **kwargs):
    """
    Log the git command that the user selected.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param command: ``commit``, ``push`` or ``pull``.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: git %s started", project_id, command)


@receiver(app_git_succeeded, dispatch_uid="app_builder_app_git_succeeded")
def app_git_succeeded_receiver(sender, project_id: int, command: str, **kwargs):
    """
    Log that a git command succeeded.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param command: ``commit``, ``push`` or ``pull``.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: git %s succeeded", project_id, command)


@receiver(app_git_failed, dispatch_uid="app_builder_app_git_failed")
def app_git_failed_receiver(sender, project_id: int, command: str, **kwargs):
    """
    Log that a git command failed.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param command: ``commit``, ``push`` or ``pull``.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.warning("app %s: git %s failed", project_id, command)


@receiver(app_team_started, dispatch_uid="app_builder_app_team_started")
def app_team_started_receiver(sender, project_id: int, run_id: int, **kwargs):
    """
    Log that the team was started, with the id of the run, by which the Orchestrator's own entries can be found.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param run_id: The id of the orchestration run.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: its team started, orchestration run %s", project_id, run_id)


@receiver(app_team_refused, dispatch_uid="app_builder_app_team_refused")
def app_team_refused_receiver(sender, project_id: int, **kwargs):
    """
    Log that the team could not be started.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.warning("app %s: its team can't start", project_id)


@receiver(app_team_answered, dispatch_uid="app_builder_app_team_answered")
def app_team_answered_receiver(sender, project_id: int, run_id: int, **kwargs):
    """
    Log that the user answered the team's question, without the answer.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param run_id: The id of the orchestration run.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: its team got an answer, orchestration run %s", project_id, run_id)


@receiver(app_team_cancelled, dispatch_uid="app_builder_app_team_cancelled")
def app_team_cancelled_receiver(sender, project_id: int, run_id: int, **kwargs):
    """
    Log that the team was stopped.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param run_id: The id of the orchestration run.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: its team was stopped, orchestration run %s", project_id, run_id)


@receiver(app_database_script_approved, dispatch_uid="app_builder_app_database_script_approved")
def app_database_script_approved_receiver(sender, project_id: int, script_id: int, **kwargs):
    """
    Log that the user approved an SQL script, identified only by its id.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param script_id: The id of the script.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: the person allowed SQL script %s", project_id, script_id)


@receiver(app_deboard_initiated, dispatch_uid="app_builder_app_deboard_initiated")
def app_deboard_initiated_receiver(sender, project_id: int, pack_id: str, **kwargs):
    """
    Log that the user requested an archive of the app.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param pack_id: The id of the archive.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: preparing its download %s", project_id, pack_id)


@receiver(app_deboard_succeeded, dispatch_uid="app_builder_app_deboard_succeeded")
def app_deboard_succeeded_receiver(sender, project_id: int, pack_id: str, size_bytes: int, **kwargs):
    """
    Log that the archive of an app is ready.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param pack_id: The id of the archive.
    :param size_bytes: The size of the archive, in bytes.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: its download %s is ready, %s bytes", project_id, pack_id, size_bytes)


@receiver(app_deboard_failed, dispatch_uid="app_builder_app_deboard_failed")
def app_deboard_failed_receiver(sender, project_id: int, pack_id: str, error: str, **kwargs):
    """
    Log that the archive of an app could not be built.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param pack_id: The id of the archive.
    :param error: The name of the exception's class.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.warning("app %s: its download %s couldn't be made (%s)", project_id, pack_id, error)


@receiver(app_deboard_downloaded, dispatch_uid="app_builder_app_deboard_downloaded")
def app_deboard_downloaded_receiver(sender, project_id: int, pack_id: str, **kwargs):
    """
    Log that the user obtained the archive's download link.

    The link itself is never logged, because it grants access to the archive.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param pack_id: The id of the archive.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: its download %s was fetched", project_id, pack_id)


@receiver(app_removal_initiated, dispatch_uid="app_builder_app_removal_initiated")
def app_removal_initiated_receiver(sender, project_id: int, **kwargs):
    """
    Log that the deletion of an app's resources has begun.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: removing its resources from Smarter", project_id)


@receiver(app_removal_succeeded, dispatch_uid="app_builder_app_removal_succeeded")
def app_removal_succeeded_receiver(sender, project_id: int, count: int, **kwargs):
    """
    Log that all of an app's resources were deleted.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param count: The number of resources deleted.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("app %s: removed all its %s resources", project_id, count)


@receiver(app_removal_failed, dispatch_uid="app_builder_app_removal_failed")
def app_removal_failed_receiver(sender, project_id: int, count: int, **kwargs):
    """
    Log that one or more of an app's resources were not deleted.

    :param sender: The sender of the signal.
    :param project_id: The app's id.
    :param count: The number of resources that were not deleted.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.warning("app %s: kept %s of its resources", project_id, count)


@receiver(app_builder_initialization_initiated, dispatch_uid="app_builder_initialization_initiated")
def app_builder_initialization_initiated_receiver(sender, **kwargs):
    """
    Log that App Builder's own manifests are being applied.

    :param sender: The sender of the signal.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("initializing App Builder")


@receiver(app_builder_initialization_succeeded, dispatch_uid="app_builder_initialization_succeeded")
def app_builder_initialization_succeeded_receiver(sender, count: int, **kwargs):
    """
    Log that App Builder was initialized successfully.

    :param sender: The sender of the signal.
    :param count: The number of manifests applied.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("App Builder is ready, %s manifests applied", count)


@receiver(app_builder_initialization_failed, dispatch_uid="app_builder_initialization_failed")
def app_builder_initialization_failed_receiver(sender, count: int, **kwargs):
    """
    Log that App Builder could not be initialized.

    :param sender: The sender of the signal.
    :param count: The number of manifests that failed.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.warning("App Builder isn't ready, %s manifests failed", count)
