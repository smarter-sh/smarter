"""
Django signal receivers of the App Builder app.

Together, they write in the log the whole story of what App Builder does.

Each line starts with the app's id, so that searching the log for ``app 42:`` tells that app's story, in order. Two other
apps tell the parts that they do: the Orchestrator, each LLMClient of the team (search for the run's id), and the prompt app,
each tool call. Three receivers also do what follows: a new or renamed app has its repository generated, and one whose
manifests change has its architecture drawn.

What a person writes in an app is private to them, so only ids, kinds and counts are logged: never a name, a path, a
command or an error's message.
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
    Log it, and have a worker generate the app's repository.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: created", project_id)
    queue_generate_app_repository(project_id)


@receiver(app_renamed, dispatch_uid="app_builder_app_renamed")
def app_renamed_receiver(sender, project_id: int, **kwargs):
    """
    Log it, and have a worker generate the app's repository again, whose files mention its name and description.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: renamed or described", project_id)
    queue_generate_app_repository(project_id)


@receiver(app_deleted, dispatch_uid="app_builder_app_deleted")
def app_deleted_receiver(sender, project_id: int, **kwargs):
    """
    Log that an app was deleted.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: deleted", project_id)


@receiver(app_session_started, dispatch_uid="app_builder_app_session_started")
def app_session_started_receiver(sender, project_id: int, prompt_id: int, **kwargs):
    """
    Log that an app's conversation started.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param prompt_id: The chat session's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: its conversation started, session %s", project_id, prompt_id)


@receiver(app_session_forgotten, dispatch_uid="app_builder_app_session_forgotten")
def app_session_forgotten_receiver(sender, project_id: int, prompt_id: int, **kwargs):
    """
    Log that an app's conversation was deleted.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param prompt_id: The chat session's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: its conversation, session %s, was deleted", project_id, prompt_id)


@receiver(app_repository_initiated, dispatch_uid="app_builder_app_repository_initiated")
def app_repository_initiated_receiver(sender, project_id: int, **kwargs):
    """
    Log that a worker starts to generate an app's repository.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: generating its repository from smarter-cookiecutter", project_id)


@receiver(app_repository_succeeded, dispatch_uid="app_builder_app_repository_succeeded")
def app_repository_succeeded_receiver(sender, project_id: int, count: int, **kwargs):
    """
    Log that an app's repository was generated.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param count: How many.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: generated its repository, %s files", project_id, count)


@receiver(app_repository_failed, dispatch_uid="app_builder_app_repository_failed")
def app_repository_failed_receiver(sender, project_id: int, error: str, will_retry: bool, **kwargs):
    """
    Log that an app's repository couldn't be generated.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param error: The exception's class.
    :param will_retry: Whether Celery tries again.
    :param kwargs: Other signal arguments (unused).
    """
    logger.warning("app %s: its repository couldn't be generated (%s), will retry: %s", project_id, error, will_retry)


@receiver(app_file_saved, dispatch_uid="app_builder_app_file_saved")
def app_file_saved_receiver(sender, project_id: int, file_id: int, **kwargs):
    """
    Log that a file was saved.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param file_id: The file's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: saved file %s", project_id, file_id)


@receiver(app_file_deleted, dispatch_uid="app_builder_app_file_deleted")
def app_file_deleted_receiver(sender, project_id: int, file_id: int, **kwargs):
    """
    Log that a file was deleted.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param file_id: The file's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: deleted file %s", project_id, file_id)


@receiver(app_manifests_changed, dispatch_uid="app_builder_app_manifests_changed")
def app_manifests_changed_receiver(sender, project: AppProject, **kwargs):
    """
    Draw the app's architecture again, in the same transaction, so that its repository always has the current picture.

    :param sender: What sent the signal.
    :param project: The app, whose row is locked.
    :param kwargs: Other signal arguments (unused).
    """
    save_architecture(project)


@receiver(app_architecture_drawn, dispatch_uid="app_builder_app_architecture_drawn")
def app_architecture_drawn_receiver(sender, project_id: int, **kwargs):
    """
    Log that the picture of an app's architecture changed.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: drew its architecture", project_id)


@receiver(app_manifest_validated, dispatch_uid="app_builder_app_manifest_validated")
def app_manifest_validated_receiver(sender, project_id: int, kind: str, **kwargs):
    """
    Log that a manifest is valid.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param kind: Its kind.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: wrote a valid %s manifest", project_id, kind)


@receiver(app_manifest_refused, dispatch_uid="app_builder_app_manifest_refused")
def app_manifest_refused_receiver(sender, project_id: int, **kwargs):
    """
    Log that a manifest isn't valid, but not why, which may quote it.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: a manifest isn't valid, so App Builder corrects it", project_id)


@receiver(app_apply_initiated, dispatch_uid="app_builder_app_apply_initiated")
def app_apply_initiated_receiver(sender, project_id: int, count: int, **kwargs):
    """
    Log that manifests are about to be applied.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param count: How many.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: applying %s manifests", project_id, count)


@receiver(app_apply_succeeded, dispatch_uid="app_builder_app_apply_succeeded")
def app_apply_succeeded_receiver(sender, project_id: int, count: int, **kwargs):
    """
    Log that every manifest was applied.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param count: How many.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: applied all %s manifests", project_id, count)


@receiver(app_apply_failed, dispatch_uid="app_builder_app_apply_failed")
def app_apply_failed_receiver(sender, project_id: int, count: int, **kwargs):
    """
    Log that manifests weren't applied.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param count: How many.
    :param kwargs: Other signal arguments (unused).
    """
    logger.warning("app %s: %s manifests weren't applied", project_id, count)


@receiver(app_apply_refused, dispatch_uid="app_builder_app_apply_refused")
def app_apply_refused_receiver(sender, project_id: int, **kwargs):
    """
    Log that nothing was applied.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.warning("app %s: nothing was applied, because its manifests can't be", project_id)


@receiver(app_manifest_applied, dispatch_uid="app_builder_app_manifest_applied")
def app_manifest_applied_receiver(sender, project_id: int, kind: str, **kwargs):
    """
    Log that a manifest was applied.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param kind: Its kind.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: applied its %s manifest", project_id, kind)


@receiver(app_manifest_apply_failed, dispatch_uid="app_builder_app_manifest_apply_failed")
def app_manifest_apply_failed_receiver(sender, project_id: int, kind: str, **kwargs):
    """
    Log that a manifest wasn't applied, but not why, which may quote it.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param kind: Its kind.
    :param kwargs: Other signal arguments (unused).
    """
    logger.warning("app %s: its %s manifest wasn't applied", project_id, kind)


@receiver(app_secret_requested, dispatch_uid="app_builder_app_secret_requested")
def app_secret_requested_receiver(sender, project_id: int, **kwargs):
    """
    Log that App Builder asks for a Secret.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: asked the person for a Secret", project_id)


@receiver(app_secret_saved, dispatch_uid="app_builder_app_secret_saved")
def app_secret_saved_receiver(sender, project_id: int, secret_id: int, **kwargs):
    """
    Log that the person entered a Secret, by its id.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param secret_id: The Secret's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: saved Secret %s", project_id, secret_id)


@receiver(app_record_saved, dispatch_uid="app_builder_app_record_saved")
def app_record_saved_receiver(sender, project_id: int, kind: str, **kwargs):
    """
    Log that a requirement, a decision or a note was saved, but not what it says.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param kind: Its kind.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: noted a %s", project_id, kind)


@receiver(app_record_withdrawn, dispatch_uid="app_builder_app_record_withdrawn")
def app_record_withdrawn_receiver(sender, project_id: int, **kwargs):
    """
    Log that a requirement, a decision or a note no longer holds.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: withdrew a note", project_id)


@receiver(app_folder_connected, dispatch_uid="app_builder_app_folder_connected")
def app_folder_connected_receiver(sender, project_id: int, is_new: bool, **kwargs):
    """
    Log that a folder is connected.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param is_new: Whether the app wasn't last connected to this folder.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: a folder is connected, new: %s", project_id, is_new)


@receiver(app_folder_refused, dispatch_uid="app_builder_app_folder_refused")
def app_folder_refused_receiver(sender, project_id: int, **kwargs):
    """
    Log that a folder can't be connected.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.warning("app %s: a folder was refused, because its cli has another contract version", project_id)


@receiver(app_folder_disconnected, dispatch_uid="app_builder_app_folder_disconnected")
def app_folder_disconnected_receiver(sender, project_id: int, **kwargs):
    """
    Log that a folder is disconnected.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: its folder is disconnected", project_id)


@receiver(app_folder_synced, dispatch_uid="app_builder_app_folder_synced")
def app_folder_synced_receiver(sender, project_id: int, received: int, sent: int, **kwargs):
    """
    Log what a folder and its app exchanged.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param received: How many files the folder changed.
    :param sent: How many files the app changed.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: received %s files from its folder, and sent %s", project_id, received, sent)


@receiver(app_folder_conflicted, dispatch_uid="app_builder_app_folder_conflicted")
def app_folder_conflicted_receiver(sender, project_id: int, count: int, **kwargs):
    """
    Log that files changed on both sides.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param count: How many.
    :param kwargs: Other signal arguments (unused).
    """
    logger.warning("app %s: %s files changed both here and in its folder", project_id, count)


@receiver(app_folder_operation_initiated, dispatch_uid="app_builder_app_folder_operation_initiated")
def app_folder_operation_initiated_receiver(sender, project_id: int, operation_id: str, kind: str, **kwargs):
    """
    Log what the cli is asked to do, but not the command or the path.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param operation_id: The operation's id.
    :param kind: Its kind.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: operation %s in its folder started, %s", project_id, operation_id, kind)


@receiver(app_folder_operation_succeeded, dispatch_uid="app_builder_app_folder_operation_succeeded")
def app_folder_operation_succeeded_receiver(sender, project_id: int, operation_id: str, kind: str, **kwargs):
    """
    Log that the cli did it.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param operation_id: The operation's id.
    :param kind: Its kind.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: operation %s in its folder succeeded, %s", project_id, operation_id, kind)


@receiver(app_folder_operation_failed, dispatch_uid="app_builder_app_folder_operation_failed")
def app_folder_operation_failed_receiver(sender, project_id: int, operation_id: str, kind: str, status: str, **kwargs):
    """
    Log that the cli didn't do it, or that the command failed.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param operation_id: The operation's id.
    :param kind: Its kind.
    :param status: Why not.
    :param kwargs: Other signal arguments (unused).
    """
    logger.warning("app %s: operation %s in its folder failed, %s: %s", project_id, operation_id, kind, status)


@receiver(app_git_initiated, dispatch_uid="app_builder_app_git_initiated")
def app_git_initiated_receiver(sender, project_id: int, command: str, **kwargs):
    """
    Log which git command the person chose.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param command: ``commit``, ``push`` or ``pull``.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: git %s started", project_id, command)


@receiver(app_git_succeeded, dispatch_uid="app_builder_app_git_succeeded")
def app_git_succeeded_receiver(sender, project_id: int, command: str, **kwargs):
    """
    Log that git did it.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param command: ``commit``, ``push`` or ``pull``.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: git %s succeeded", project_id, command)


@receiver(app_git_failed, dispatch_uid="app_builder_app_git_failed")
def app_git_failed_receiver(sender, project_id: int, command: str, **kwargs):
    """
    Log that git didn't do it.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param command: ``commit``, ``push`` or ``pull``.
    :param kwargs: Other signal arguments (unused).
    """
    logger.warning("app %s: git %s failed", project_id, command)


@receiver(app_team_started, dispatch_uid="app_builder_app_team_started")
def app_team_started_receiver(sender, project_id: int, run_id: int, **kwargs):
    """
    Log which run the Orchestrator's log goes on to describe.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param run_id: The run's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: its team started, orchestration run %s", project_id, run_id)


@receiver(app_team_refused, dispatch_uid="app_builder_app_team_refused")
def app_team_refused_receiver(sender, project_id: int, **kwargs):
    """
    Log that the team can't start.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.warning("app %s: its team can't start", project_id)


@receiver(app_team_answered, dispatch_uid="app_builder_app_team_answered")
def app_team_answered_receiver(sender, project_id: int, run_id: int, **kwargs):
    """
    Log that the team got its answer, but not what it is.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param run_id: The run's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: its team got an answer, orchestration run %s", project_id, run_id)


@receiver(app_team_cancelled, dispatch_uid="app_builder_app_team_cancelled")
def app_team_cancelled_receiver(sender, project_id: int, run_id: int, **kwargs):
    """
    Log that the team was stopped.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param run_id: The run's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: its team was stopped, orchestration run %s", project_id, run_id)


@receiver(app_database_script_approved, dispatch_uid="app_builder_app_database_script_approved")
def app_database_script_approved_receiver(sender, project_id: int, script_id: int, **kwargs):
    """
    Log that the person allowed an SQL script, by its id.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param script_id: The script's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: the person allowed SQL script %s", project_id, script_id)


@receiver(app_deboard_initiated, dispatch_uid="app_builder_app_deboard_initiated")
def app_deboard_initiated_receiver(sender, project_id: int, pack_id: str, **kwargs):
    """
    Log that a worker is to make an app's file.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param pack_id: The file's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: preparing its download %s", project_id, pack_id)


@receiver(app_deboard_succeeded, dispatch_uid="app_builder_app_deboard_succeeded")
def app_deboard_succeeded_receiver(sender, project_id: int, pack_id: str, size_bytes: int, **kwargs):
    """
    Log that an app's file is ready.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param pack_id: The file's id.
    :param size_bytes: The file's size.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: its download %s is ready, %s bytes", project_id, pack_id, size_bytes)


@receiver(app_deboard_failed, dispatch_uid="app_builder_app_deboard_failed")
def app_deboard_failed_receiver(sender, project_id: int, pack_id: str, error: str, **kwargs):
    """
    Log that an app's file couldn't be made.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param pack_id: The file's id.
    :param error: The exception's class.
    :param kwargs: Other signal arguments (unused).
    """
    logger.warning("app %s: its download %s couldn't be made (%s)", project_id, pack_id, error)


@receiver(app_deboard_downloaded, dispatch_uid="app_builder_app_deboard_downloaded")
def app_deboard_downloaded_receiver(sender, project_id: int, pack_id: str, **kwargs):
    """
    Log that the person got the file's link, but not the link, which lets anyone read the file.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param pack_id: The file's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: its download %s was fetched", project_id, pack_id)


@receiver(app_removal_initiated, dispatch_uid="app_builder_app_removal_initiated")
def app_removal_initiated_receiver(sender, project_id: int, **kwargs):
    """
    Log that an app's resources are about to be deleted.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: removing its resources from Smarter", project_id)


@receiver(app_removal_succeeded, dispatch_uid="app_builder_app_removal_succeeded")
def app_removal_succeeded_receiver(sender, project_id: int, count: int, **kwargs):
    """
    Log that an app's resources are gone.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param count: How many.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("app %s: removed all its %s resources", project_id, count)


@receiver(app_removal_failed, dispatch_uid="app_builder_app_removal_failed")
def app_removal_failed_receiver(sender, project_id: int, count: int, **kwargs):
    """
    Log that resources were kept.

    :param sender: What sent the signal.
    :param project_id: The app's id.
    :param count: How many.
    :param kwargs: Other signal arguments (unused).
    """
    logger.warning("app %s: kept %s of its resources", project_id, count)


@receiver(app_builder_initialization_initiated, dispatch_uid="app_builder_initialization_initiated")
def app_builder_initialization_initiated_receiver(sender, **kwargs):
    """
    Log that App Builder's own manifests are about to be applied.

    :param sender: What sent the signal.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("initializing App Builder")


@receiver(app_builder_initialization_succeeded, dispatch_uid="app_builder_initialization_succeeded")
def app_builder_initialization_succeeded_receiver(sender, count: int, **kwargs):
    """
    Log that App Builder is ready to use.

    :param sender: What sent the signal.
    :param count: How many.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("App Builder is ready, %s manifests applied", count)


@receiver(app_builder_initialization_failed, dispatch_uid="app_builder_initialization_failed")
def app_builder_initialization_failed_receiver(sender, count: int, **kwargs):
    """
    Log that App Builder couldn't be set up.

    :param sender: What sent the signal.
    :param count: How many.
    :param kwargs: Other signal arguments (unused).
    """
    logger.warning("App Builder isn't ready, %s manifests failed", count)
