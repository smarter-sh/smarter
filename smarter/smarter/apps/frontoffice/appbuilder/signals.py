"""
Signals of the App Builder app: everything that happens to a person's app, from its first message to its removal.

An operation that can fail has three: ``_initiated`` when it starts, then either ``_succeeded`` or ``_failed``. Each carries
``project_id``, the id of the app's ``AppProject``, and what its docstring lists. None carries what is private to the person:
a file's text, a Secret's value, a link, or an error's message, which may quote any of them.

App Builder's own receivers (:mod:`smarter.apps.frontoffice.appbuilder.receivers`) log each one, generate the repository of an
app that is created or renamed, and draw its architecture when its manifests change.

Example::

    from django.dispatch import receiver
    from smarter.apps.frontoffice.appbuilder.signals import app_repository_failed

    @receiver(app_repository_failed)
    def notify(sender, project_id, error, will_retry, **kwargs):
        ...
"""

from django.dispatch import Signal

# An app.

app_created = Signal()
"""
Sent when a person starts an app.

Arguments:
    project_id (int): The app's id.

Example::

    app_created.send(sender=create_project, project_id=project.pk)
"""

app_renamed = Signal()
"""
Sent when an app gets another name or description, from the person or from App Builder.

Arguments:
    project_id (int): The app's id.

Example::

    app_renamed.send(sender=rename_project, project_id=project.pk)
"""

app_deleted = Signal()
"""
Sent when an app was deleted, with its files and its conversation.

``project_id`` is the id that it had.

Arguments:
    project_id (int): The app's id.

Example::

    app_deleted.send(sender=delete_project, project_id=project.pk)
"""

app_session_started = Signal()
"""
Sent when an app's conversation starts.

Arguments:
    project_id (int): The app's id.
    prompt_id (int): The id of the chat session.

Example::

    app_session_started.send(sender=open_session, project_id=project.pk, prompt_id=prompt_id)
"""

app_session_forgotten = Signal()
"""
Sent when a person deleted an app's conversation, and kept the app.

Arguments:
    project_id (int): The app's id.
    prompt_id (int): The id that the chat session had.

Example::

    app_session_forgotten.send(sender=forget_session, project_id=project.pk, prompt_id=prompt_id)
"""

# Generating the repository from smarter-cookiecutter, in a worker.

app_repository_initiated = Signal()
"""
Sent when a worker starts to generate an app's repository.

Arguments:
    project_id (int): The app's id.

Example::

    app_repository_initiated.send(sender=generate_app_repository, project_id=project.pk)
"""

app_repository_succeeded = Signal()
"""
Sent when an app's repository was generated, and its files are saved.

Arguments:
    project_id (int): The app's id.
    count (int): How many files it has.

Example::

    app_repository_succeeded.send(sender=generate_app_repository, project_id=project.pk, count=count)
"""

app_repository_failed = Signal()
"""
Sent when an attempt to generate an app's repository failed.

Arguments:
    project_id (int): The app's id.
    error (str): The exception's class.
    will_retry (bool): Whether Celery tries again.

Example::

    app_repository_failed.send(
        sender=generate_app_repository, project_id=project.pk, error=error, will_retry=will_retry
    )
"""

# An app's files.

app_file_saved = Signal()
"""
Sent when a file of an app was saved, whoever wrote it.

Arguments:
    project_id (int): The app's id.
    file_id (int): The ``AppFile``'s id.

Example::

    app_file_saved.send(sender=write_file, project_id=project.pk, file_id=file_id)
"""

app_file_deleted = Signal()
"""
Sent when a file of an app was deleted.

Arguments:
    project_id (int): The app's id.
    file_id (int): The ``AppFile``'s id, whose row stays.

Example::

    app_file_deleted.send(sender=write_file, project_id=project.pk, file_id=file_id)
"""

app_manifests_changed = Signal()
"""
Sent when an app's manifests, or the name that its picture shows, changed.

It is sent in the transaction that saves
them.

Arguments:
    project_id (int): The app's id.
    project (AppProject): The app, whose row is locked.

Example::

    app_manifests_changed.send(sender=write_file, project_id=project.pk, project=project)
"""

app_architecture_drawn = Signal()
"""
Sent when the picture of an app's architecture changed.

Arguments:
    project_id (int): The app's id.

Example::

    app_architecture_drawn.send(sender=save_architecture, project_id=project.pk)
"""

app_manifest_validated = Signal()
"""
Sent when a manifest that App Builder wrote is valid.

Arguments:
    project_id (int): The app's id.
    kind (str): Its kind.

Example::

    app_manifest_validated.send(sender=FileTools, project_id=project.pk, kind=kind)
"""

app_manifest_refused = Signal()
"""
Sent when a manifest that App Builder wrote isn't valid, so it wasn't saved.

App Builder corrects it.

Arguments:
    project_id (int): The app's id.

Example::

    app_manifest_refused.send(sender=FileTools, project_id=project.pk)
"""

# Applying manifests to the platform.

app_apply_initiated = Signal()
"""
Sent when App Builder, or the person with the page's command, starts to apply manifests.

Arguments:
    project_id (int): The app's id.
    count (int): How many manifests.

Example::

    app_apply_initiated.send(sender=FileTools, project_id=project.pk, count=count)
"""

app_apply_succeeded = Signal()
"""
Sent when every manifest was applied.

Arguments:
    project_id (int): The app's id.
    count (int): How many manifests.

Example::

    app_apply_succeeded.send(sender=FileTools, project_id=project.pk, count=count)
"""

app_apply_failed = Signal()
"""
Sent when a manifest, or several, failed to apply.

Those that didn't need them were applied.

Arguments:
    project_id (int): The app's id.
    count (int): How many manifests weren't applied.

Example::

    app_apply_failed.send(sender=FileTools, project_id=project.pk, count=count)
"""

app_apply_refused = Signal()
"""
Sent when nothing was applied, because a manifest would replace a resource that the app didn't make, or is missing.

Arguments:
    project_id (int): The app's id.

Example::

    app_apply_refused.send(sender=FileTools, project_id=project.pk)
"""

app_manifest_applied = Signal()
"""
Sent when one manifest was applied.

Arguments:
    project_id (int): The app's id.
    path (str): Its path in the repository.
    kind (str): Its kind.
    name (str): Its name.

Example::

    app_manifest_applied.send(sender=FileTools, project_id=project.pk, path=path, kind=kind, name=name)
"""

app_manifest_apply_failed = Signal()
"""
Sent when one manifest wasn't applied.

Arguments:
    project_id (int): The app's id.
    path (str): Its path in the repository.
    kind (str): Its kind.
    name (str): Its name.

Example::

    app_manifest_apply_failed.send(sender=FileTools, project_id=project.pk, path=path, kind=kind, name=name)
"""

# What App Builder learns.

app_secret_requested = Signal()
"""
Sent when App Builder asks the person for a Secret.

Arguments:
    project_id (int): The app's id.
    name (str): The Secret's name.

Example::

    app_secret_requested.send(sender=save_app_secret, project_id=project.pk, name=name)
"""

app_secret_saved = Signal()
"""
Sent when the person entered a Secret's value, which no signal carries.

Arguments:
    project_id (int): The app's id.
    secret_id (int): The Secret's id.

Example::

    app_secret_saved.send(sender=save_secret, project_id=project.pk, secret_id=secret_id)
"""

app_record_saved = Signal()
"""
Sent when a requirement, a decision or a note was saved.

Arguments:
    project_id (int): The app's id.
    kind (str): Which of them it is.

Example::

    app_record_saved.send(sender=save_app_record, project_id=project.pk, kind=kind)
"""

app_record_withdrawn = Signal()
"""
Sent when a requirement, a decision or a note no longer holds.

Arguments:
    project_id (int): The app's id.

Example::

    app_record_withdrawn.send(sender=withdraw_app_record, project_id=project.pk)
"""

# The folder on the person's computer.

app_folder_connected = Signal()
"""
Sent when the smarter cli connects a folder.

Arguments:
    project_id (int): The app's id.
    is_new (bool): Whether the app wasn't last connected to this folder.

Example::

    app_folder_connected.send(sender=AppConnectApiView, project_id=project.pk, is_new=is_new)
"""

app_folder_refused = Signal()
"""
Sent when a folder can't be connected, because its cli is older or newer than the platform's contract.

Arguments:
    project_id (int): The app's id.

Example::

    app_folder_refused.send(sender=AppConnectApiView, project_id=project.pk)
"""

app_folder_disconnected = Signal()
"""
Sent when the cli ends its connection.

One that is simply lost expires by itself, and sends nothing.

Arguments:
    project_id (int): The app's id.

Example::

    app_folder_disconnected.send(sender=AppDisconnectApiView, project_id=project.pk)
"""

app_folder_synced = Signal()
"""
Sent when the folder and the app exchange files.

Arguments:
    project_id (int): The app's id.
    received (int): How many files the folder changed.
    sent (int): How many files the app changed.

Example::

    app_folder_synced.send(sender=sync_folder, project_id=project.pk, received=received, sent=sent)
"""

app_folder_conflicted = Signal()
"""
Sent when files changed on both sides, so that App Builder asks the person which version to keep.

Arguments:
    project_id (int): The app's id.
    count (int): How many files.

Example::

    app_folder_conflicted.send(sender=sync_folder, project_id=project.pk, count=count)
"""

app_folder_operation_initiated = Signal()
"""
Sent when the cli is asked to read, write or delete a file, or to run a command.

Arguments:
    project_id (int): The app's id.
    operation_id (str): The operation's id.
    kind (str): What is to be done.

Example::

    app_folder_operation_initiated.send(
        sender=ConnectedFolder, project_id=project.pk, operation_id=operation_id, kind=kind
    )
"""

app_folder_operation_succeeded = Signal()
"""
Sent when the cli did it.

Arguments:
    project_id (int): The app's id.
    operation_id (str): The operation's id.
    kind (str): What was done.

Example::

    app_folder_operation_succeeded.send(
        sender=ConnectedFolder, project_id=project.pk, operation_id=operation_id, kind=kind
    )
"""

app_folder_operation_failed = Signal()
"""
Sent when the cli didn't do it, or the command failed.

Arguments:
    project_id (int): The app's id.
    operation_id (str): The operation's id.
    kind (str): What was to be done.
    status (str): Why not, e.g. ``denied`` by the person's rules, or ``done`` for a command that failed.

Example::

    app_folder_operation_failed.send(
        sender=ConnectedFolder, project_id=project.pk, operation_id=operation_id, kind=kind, status=status
    )
"""

app_git_initiated = Signal()
"""
Sent when the person chooses Commit, Push or Pull.

Arguments:
    project_id (int): The app's id.
    command (str): ``commit``, ``push`` or ``pull``.

Example::

    app_git_initiated.send(sender=run_git, project_id=project.pk, command=command)
"""

app_git_succeeded = Signal()
"""
Sent when git did it.

Arguments:
    project_id (int): The app's id.
    command (str): ``commit``, ``push`` or ``pull``.

Example::

    app_git_succeeded.send(sender=run_git, project_id=project.pk, command=command)
"""

app_git_failed = Signal()
"""
Sent when git didn't do it.

Arguments:
    project_id (int): The app's id.
    command (str): ``commit``, ``push`` or ``pull``.

Example::

    app_git_failed.send(sender=run_git, project_id=project.pk, command=command)
"""

# App Builder's team. The Orchestrator's own signals say how its run goes on.

app_team_started = Signal()
"""
Sent when App Builder starts its team.

Arguments:
    project_id (int): The app's id.
    run_id (int): The ``OrchestrationRun``'s id.

Example::

    app_team_started.send(sender=TeamTools, project_id=project.pk, run_id=run_id)
"""

app_team_refused = Signal()
"""
Sent when the team can't start.

Arguments:
    project_id (int): The app's id.

Example::

    app_team_refused.send(sender=TeamTools, project_id=project.pk)
"""

app_team_answered = Signal()
"""
Sent when the team gets the answer to its question.

Arguments:
    project_id (int): The app's id.
    run_id (int): The ``OrchestrationRun``'s id.

Example::

    app_team_answered.send(sender=TeamTools, project_id=project.pk, run_id=run_id)
"""

app_team_cancelled = Signal()
"""
Sent when the person, or App Builder for them, stops the team.

Arguments:
    project_id (int): The app's id.
    run_id (int): The ``OrchestrationRun``'s id.

Example::

    app_team_cancelled.send(sender=TeamTools, project_id=project.pk, run_id=run_id)
"""

# An app's own database.

app_database_script_approved = Signal()
"""
Sent when a worker is to run an SQL script, which the person has read and allowed.

Arguments:
    project_id (int): The app's id.
    script_id (int): The ``DatabaseScript``'s id, whose status says how it went.

Example::

    app_database_script_approved.send(sender=DatabaseTools, project_id=project.pk, script_id=script_id)
"""

# Taking an app out of Smarter.

app_deboard_initiated = Signal()
"""
Sent when the person asks for the file that holds their app.

Arguments:
    project_id (int): The app's id.
    pack_id (str): The file's id.

Example::

    app_deboard_initiated.send(sender=begin_pack, project_id=project.pk, pack_id=pack_id)
"""

app_deboard_succeeded = Signal()
"""
Sent when a worker made the file.

Arguments:
    project_id (int): The app's id.
    pack_id (str): The file's id.
    size_bytes (int): Its size.

Example::

    app_deboard_succeeded.send(
        sender=build_app_deboard_pack, project_id=project.pk, pack_id=pack_id, size_bytes=size_bytes
    )
"""

app_deboard_failed = Signal()
"""
Sent when a worker couldn't make the file.

Arguments:
    project_id (int): The app's id.
    pack_id (str): The file's id.
    error (str): The exception's class.

Example::

    app_deboard_failed.send(sender=build_app_deboard_pack, project_id=project.pk, pack_id=pack_id, error=error)
"""

app_deboard_downloaded = Signal()
"""
Sent when the person gets the file's link, which no signal carries.

Arguments:
    project_id (int): The app's id.
    pack_id (str): The file's id.

Example::

    app_deboard_downloaded.send(sender=mark_downloaded, project_id=project.pk, pack_id=pack_id)
"""

app_removal_initiated = Signal()
"""
Sent when the person has the resources that the app made deleted.

Arguments:
    project_id (int): The app's id.

Example::

    app_removal_initiated.send(sender=remove_app, project_id=project.pk)
"""

app_removal_succeeded = Signal()
"""
Sent when every resource that the app made is gone.

Arguments:
    project_id (int): The app's id.
    count (int): How many were deleted.

Example::

    app_removal_succeeded.send(sender=remove_app, project_id=project.pk, count=count)
"""

app_removal_failed = Signal()
"""
Sent when resources were kept, because something else uses them, or because the app wasn't downloaded.

Arguments:
    project_id (int): The app's id.
    count (int): How many were kept.

Example::

    app_removal_failed.send(sender=remove_app, project_id=project.pk, count=count)
"""

# Setting App Builder up on a platform. These have no ``project_id``.

app_builder_initialization_initiated = Signal()
"""
Sent when ``manage.py initialize_app_builder`` starts to apply App Builder's own manifests.

Example::

    app_builder_initialization_initiated.send(sender=Command)
"""

app_builder_initialization_succeeded = Signal()
"""
Sent when App Builder is ready to use.

Arguments:
    count (int): How many manifests were applied.

Example::

    app_builder_initialization_succeeded.send(sender=Command, count=count)
"""

app_builder_initialization_failed = Signal()
"""
Sent when App Builder's own manifests failed to apply.

Arguments:
    count (int): How many failed, or 0 if none was tried.

Example::

    app_builder_initialization_failed.send(sender=Command, count=count)
"""

__all__ = [
    "app_apply_failed",
    "app_apply_initiated",
    "app_apply_refused",
    "app_apply_succeeded",
    "app_architecture_drawn",
    "app_builder_initialization_failed",
    "app_builder_initialization_initiated",
    "app_builder_initialization_succeeded",
    "app_created",
    "app_database_script_approved",
    "app_deboard_downloaded",
    "app_deboard_failed",
    "app_deboard_initiated",
    "app_deboard_succeeded",
    "app_deleted",
    "app_file_deleted",
    "app_file_saved",
    "app_folder_conflicted",
    "app_folder_connected",
    "app_folder_disconnected",
    "app_folder_operation_failed",
    "app_folder_operation_initiated",
    "app_folder_operation_succeeded",
    "app_folder_refused",
    "app_folder_synced",
    "app_git_failed",
    "app_git_initiated",
    "app_git_succeeded",
    "app_manifest_applied",
    "app_manifest_apply_failed",
    "app_manifest_refused",
    "app_manifest_validated",
    "app_manifests_changed",
    "app_record_saved",
    "app_record_withdrawn",
    "app_removal_failed",
    "app_removal_initiated",
    "app_removal_succeeded",
    "app_renamed",
    "app_repository_failed",
    "app_repository_initiated",
    "app_repository_succeeded",
    "app_secret_requested",
    "app_secret_saved",
    "app_session_forgotten",
    "app_session_started",
    "app_team_answered",
    "app_team_cancelled",
    "app_team_refused",
    "app_team_started",
]
