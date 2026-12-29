"""
Events: the signals that App Builder sends throughout the life of an app, from its creation to its removal.

A Django signal lets one part of a program announce an event, and lets other parts respond to the event, without either
knowing about the other. For example, the code that saves a file sends :data:`app_file_saved`, and does not need to know
who responds to it. Two modules respond to App Builder's signals:

- :mod:`~smarter.apps.frontoffice.appbuilder.receivers` logs every signal. It also generates the repository of an app
  that is created or renamed, and redraws the architecture diagram of an app whose manifests change.
- :mod:`~smarter.apps.frontoffice.appbuilder.live.receivers` forwards most of the signals to the user's browser, so that
  the page of the project shows each change immediately.

**The names of the signals**

An operation that can fail has three signals. The signal that ends in ``_initiated`` is sent when the operation starts.
It is followed by the signal that ends in ``_succeeded``, or by the one that ends in ``_failed``. For example, a worker
that generates an app's repository sends :data:`app_repository_initiated`, and then :data:`app_repository_succeeded` or
:data:`app_repository_failed`. A request that is rejected before any work starts has a signal that ends in ``_refused``.

**The arguments of the signals**

Every signal about an app has a ``project_id`` argument, the id of the ``AppProject``. The documentation of each signal
lists the others. The three signals about the initialization of App Builder itself have no ``project_id``.

No signal includes the contents of a file, the value of a Secret, a download link, or the message of an exception, which
may quote any of these.

**Responding to a signal**

.. code-block:: python

    from django.dispatch import receiver
    from smarter.apps.frontoffice.appbuilder.signals import app_repository_failed

    @receiver(app_repository_failed)
    def notify(sender, project_id, error, will_retry, **kwargs):
        ...
"""

from django.dispatch import Signal

# The lifecycle of an app.

app_created = Signal()
"""
Sent when a user creates an app.

**Arguments**

- ``project_id`` (int): the app's id.

.. code-block:: python

    app_created.send(sender=create_project, project_id=project.pk)
"""

app_renamed = Signal()
"""
Sent when the user or App Builder changes the name or description of an app.

**Arguments**

- ``project_id`` (int): the app's id.

.. code-block:: python

    app_renamed.send(sender=rename_project, project_id=project.pk)
"""

app_deleted = Signal()
"""
Sent after an app is deleted, along with its files and its conversation.

The app's row no longer exists, so ``project_id`` is the id that it had.

**Arguments**

- ``project_id`` (int): the app's id.

.. code-block:: python

    app_deleted.send(sender=delete_project, project_id=project.pk)
"""

app_session_started = Signal()
"""
Sent when an app's chat session is created.

**Arguments**

- ``project_id`` (int): the app's id.
- ``prompt_id`` (int): the id of the chat session.

.. code-block:: python

    app_session_started.send(sender=open_session, project_id=project.pk, prompt_id=prompt_id)
"""

app_session_forgotten = Signal()
"""
Sent after a user deletes an app's conversation while keeping the app.

**Arguments**

- ``project_id`` (int): the app's id.
- ``prompt_id`` (int): the id of the deleted chat session.

.. code-block:: python

    app_session_forgotten.send(sender=forget_session, project_id=project.pk, prompt_id=prompt_id)
"""

# Generating the repository from smarter-cookiecutter, in a worker.

app_repository_initiated = Signal()
"""
Sent when a worker begins to generate an app's repository.

**Arguments**

- ``project_id`` (int): the app's id.

.. code-block:: python

    app_repository_initiated.send(sender=generate_app_repository, project_id=project.pk)
"""

app_repository_succeeded = Signal()
"""
Sent after an app's repository is generated and its files are saved.

**Arguments**

- ``project_id`` (int): the app's id.
- ``count`` (int): the number of files in the repository.

.. code-block:: python

    app_repository_succeeded.send(sender=generate_app_repository, project_id=project.pk, count=count)
"""

app_repository_failed = Signal()
"""
Sent when an attempt to generate an app's repository fails.

**Arguments**

- ``project_id`` (int): the app's id.
- ``error`` (str): the name of the exception's class.
- ``will_retry`` (bool): true if Celery will retry the task.

.. code-block:: python

    app_repository_failed.send(
        sender=generate_app_repository, project_id=project.pk, error=error, will_retry=will_retry
    )
"""

# An app's files.

app_file_saved = Signal()
"""
Sent when a file of an app is saved, whether the user, App Builder or the platform wrote it.

**Arguments**

- ``project_id`` (int): the app's id.
- ``file_id`` (int): the id of the ``AppFile``.

.. code-block:: python

    app_file_saved.send(sender=write_file, project_id=project.pk, file_id=file_id)
"""

app_file_deleted = Signal()
"""
Sent when a file of an app is marked as deleted.

**Arguments**

- ``project_id`` (int): the app's id.
- ``file_id`` (int): the id of the ``AppFile``, whose row is retained.

.. code-block:: python

    app_file_deleted.send(sender=write_file, project_id=project.pk, file_id=file_id)
"""

app_manifests_changed = Signal()
"""
Sent when an app's manifests change, or the app's name, which its architecture diagram displays.

It is sent within the transaction that saves the change.

**Arguments**

- ``project_id`` (int): the app's id.
- ``project`` (AppProject): the app, whose database row is locked by the current transaction.

.. code-block:: python

    app_manifests_changed.send(sender=write_file, project_id=project.pk, project=project)
"""

app_architecture_drawn = Signal()
"""
Sent when an app's architecture diagram changes.

**Arguments**

- ``project_id`` (int): the app's id.

.. code-block:: python

    app_architecture_drawn.send(sender=save_architecture, project_id=project.pk)
"""

app_manifest_validated = Signal()
"""
Sent when a manifest that App Builder wrote passes validation.

**Arguments**

- ``project_id`` (int): the app's id.
- ``kind`` (str): the SAM kind of the manifest.

.. code-block:: python

    app_manifest_validated.send(sender=FileTools, project_id=project.pk, kind=kind)
"""

app_manifest_refused = Signal()
"""
Sent when a manifest that App Builder wrote fails validation, and is therefore not saved.

The validation errors are returned to the LLM, which corrects the manifest.

**Arguments**

- ``project_id`` (int): the app's id.

.. code-block:: python

    app_manifest_refused.send(sender=FileTools, project_id=project.pk)
"""

# Applying manifests to the platform.

app_apply_initiated = Signal()
"""
Sent before manifests are applied, either by App Builder or with the page's Apply command.

**Arguments**

- ``project_id`` (int): the app's id.
- ``count`` (int): the number of manifests.

.. code-block:: python

    app_apply_initiated.send(sender=FileTools, project_id=project.pk, count=count)
"""

app_apply_succeeded = Signal()
"""
Sent when every manifest of an apply operation is applied successfully.

**Arguments**

- ``project_id`` (int): the app's id.
- ``count`` (int): the number of manifests.

.. code-block:: python

    app_apply_succeeded.send(sender=FileTools, project_id=project.pk, count=count)
"""

app_apply_failed = Signal()
"""
Sent when one or more manifests of an apply operation fail.

Manifests that do not depend on those that failed are still applied.

**Arguments**

- ``project_id`` (int): the app's id.
- ``count`` (int): the number of manifests that were not applied.

.. code-block:: python

    app_apply_failed.send(sender=FileTools, project_id=project.pk, count=count)
"""

app_apply_refused = Signal()
"""
Sent when an apply operation is rejected before any manifest is applied.

This occurs when a manifest does not exist, or would replace a resource that the app did not create.

**Arguments**

- ``project_id`` (int): the app's id.

.. code-block:: python

    app_apply_refused.send(sender=FileTools, project_id=project.pk)
"""

app_manifest_applied = Signal()
"""
Sent when a single manifest is applied successfully.

**Arguments**

- ``project_id`` (int): the app's id.
- ``path`` (str): the path of the manifest in the app's repository.
- ``kind`` (str): the SAM kind of the manifest.
- ``name`` (str): the name of the resource that the manifest declares.

.. code-block:: python

    app_manifest_applied.send(sender=FileTools, project_id=project.pk, path=path, kind=kind, name=name)
"""

app_manifest_apply_failed = Signal()
"""
Sent when a single manifest fails to apply.

**Arguments**

- ``project_id`` (int): the app's id.
- ``path`` (str): the path of the manifest in the app's repository.
- ``kind`` (str): the SAM kind of the manifest.
- ``name`` (str): the name of the resource that the manifest declares.

.. code-block:: python

    app_manifest_apply_failed.send(sender=FileTools, project_id=project.pk, path=path, kind=kind, name=name)
"""

app_apply_recorded = Signal()
"""
Sent when a worker has saved the outcome of applying a manifest.

**Arguments**

- ``project_id`` (int): the app's id.
- ``file_id`` (int): the id of the manifest's ``AppFile``.
- ``is_applied`` (bool): true if the manifest was applied successfully.

.. code-block:: python

    app_apply_recorded.send(sender=save_app_apply, project_id=project.pk, file_id=file.pk, is_applied=True)
"""

# Secrets, requirements, decisions and notes.

app_secret_requested = Signal()
"""
Sent when App Builder requests a Secret from the user.

**Arguments**

- ``project_id`` (int): the app's id.
- ``name`` (str): the Secret's name.

.. code-block:: python

    app_secret_requested.send(sender=save_app_secret, project_id=project.pk, name=name)
"""

app_secret_saved = Signal()
"""
Sent when the user saves the value of a Secret.

The value itself is never included in a signal.

**Arguments**

- ``project_id`` (int): the app's id.
- ``secret_id`` (int): the Secret's id.

.. code-block:: python

    app_secret_saved.send(sender=save_secret, project_id=project.pk, secret_id=secret_id)
"""

app_record_saved = Signal()
"""
Sent when a requirement, decision or note is saved.

**Arguments**

- ``project_id`` (int): the app's id.
- ``kind`` (str): the kind of record: requirement, decision or note.

.. code-block:: python

    app_record_saved.send(sender=save_app_record, project_id=project.pk, kind=kind)
"""

app_record_withdrawn = Signal()
"""
Sent when a requirement, decision or note is withdrawn.

**Arguments**

- ``project_id`` (int): the app's id.

.. code-block:: python

    app_record_withdrawn.send(sender=withdraw_app_record, project_id=project.pk)
"""

# The folder on the person's computer.

app_folder_connected = Signal()
"""
Sent when the Smarter CLI connects a local folder to an app.

**Arguments**

- ``project_id`` (int): the app's id.
- ``is_new`` (bool): true if this is not the folder that the app was last connected to.

.. code-block:: python

    app_folder_connected.send(sender=AppConnectApiView, project_id=project.pk, is_new=is_new)
"""

app_folder_refused = Signal()
"""
Sent when a connection is rejected because the CLI and the platform implement different contract versions.

**Arguments**

- ``project_id`` (int): the app's id.

.. code-block:: python

    app_folder_refused.send(sender=AppConnectApiView, project_id=project.pk)
"""

app_folder_disconnected = Signal()
"""
Sent when the CLI closes its connection.

A connection that is lost expires without sending this signal.

**Arguments**

- ``project_id`` (int): the app's id.

.. code-block:: python

    app_folder_disconnected.send(sender=AppDisconnectApiView, project_id=project.pk)
"""

app_folder_synced = Signal()
"""
Sent when files are synchronized between the local folder and the app.

**Arguments**

- ``project_id`` (int): the app's id.
- ``received`` (int): the number of files copied from the folder to the app.
- ``sent`` (int): the number of files copied from the app to the folder.

.. code-block:: python

    app_folder_synced.send(sender=sync_folder, project_id=project.pk, received=received, sent=sent)
"""

app_folder_changed = Signal()
"""
Sent when the state of the connected folder changes: its git status, its conflicts, or whether it is synchronized.

**Arguments**

- ``project_id`` (int): the app's id.

.. code-block:: python

    app_folder_changed.send(sender=sync_folder, project_id=project.pk)
"""

app_folder_conflicted = Signal()
"""
Sent when files have changed in both the folder and the app, so the user must choose which version to keep.

**Arguments**

- ``project_id`` (int): the app's id.
- ``count`` (int): the number of files in conflict.

.. code-block:: python

    app_folder_conflicted.send(sender=sync_folder, project_id=project.pk, count=count)
"""

app_folder_operation_initiated = Signal()
"""
Sent when the CLI is instructed to read, write or delete a file, or to run a command.

**Arguments**

- ``project_id`` (int): the app's id.
- ``operation_id`` (str): the operation's id.
- ``kind`` (str): the type of operation.

.. code-block:: python

    app_folder_operation_initiated.send(
        sender=ConnectedFolder, project_id=project.pk, operation_id=operation_id, kind=kind
    )
"""

app_folder_operation_succeeded = Signal()
"""
Sent when the CLI completes an operation successfully.

**Arguments**

- ``project_id`` (int): the app's id.
- ``operation_id`` (str): the operation's id.
- ``kind`` (str): the type of operation.

.. code-block:: python

    app_folder_operation_succeeded.send(
        sender=ConnectedFolder, project_id=project.pk, operation_id=operation_id, kind=kind
    )
"""

app_folder_operation_failed = Signal()
"""
Sent when the CLI does not perform an operation, or when a command returns an error.

**Arguments**

- ``project_id`` (int): the app's id.
- ``operation_id`` (str): the operation's id.
- ``kind`` (str): the type of operation.
- ``status`` (str): the operation's final status, e.g. ``denied`` if the user's permission rules prohibit it, or
  ``done`` for a command that ran and returned an error.

.. code-block:: python

    app_folder_operation_failed.send(
        sender=ConnectedFolder, project_id=project.pk, operation_id=operation_id, kind=kind, status=status
    )
"""

app_git_initiated = Signal()
"""
Sent when the user selects Commit, Push or Pull.

**Arguments**

- ``project_id`` (int): the app's id.
- ``command`` (str): ``commit``, ``push`` or ``pull``.

.. code-block:: python

    app_git_initiated.send(sender=run_git, project_id=project.pk, command=command)
"""

app_git_succeeded = Signal()
"""
Sent when a git command succeeds.

**Arguments**

- ``project_id`` (int): the app's id.
- ``command`` (str): ``commit``, ``push`` or ``pull``.

.. code-block:: python

    app_git_succeeded.send(sender=run_git, project_id=project.pk, command=command)
"""

app_git_failed = Signal()
"""
Sent when a git command fails or cannot be run.

**Arguments**

- ``project_id`` (int): the app's id.
- ``command`` (str): ``commit``, ``push`` or ``pull``.

.. code-block:: python

    app_git_failed.send(sender=run_git, project_id=project.pk, command=command)
"""

# App Builder's team. The Orchestrator's own signals report the progress of its run.

app_team_started = Signal()
"""
Sent when App Builder starts its team.

**Arguments**

- ``project_id`` (int): the app's id.
- ``run_id`` (int): the id of the ``OrchestrationRun``.

.. code-block:: python

    app_team_started.send(sender=TeamTools, project_id=project.pk, run_id=run_id)
"""

app_team_refused = Signal()
"""
Sent when the team cannot be started.

**Arguments**

- ``project_id`` (int): the app's id.

.. code-block:: python

    app_team_refused.send(sender=TeamTools, project_id=project.pk)
"""

app_team_answered = Signal()
"""
Sent when the user's answer to the team's question is submitted.

**Arguments**

- ``project_id`` (int): the app's id.
- ``run_id`` (int): the id of the ``OrchestrationRun``.

.. code-block:: python

    app_team_answered.send(sender=TeamTools, project_id=project.pk, run_id=run_id)
"""

app_team_cancelled = Signal()
"""
Sent when the team is stopped, either by the user or by App Builder on the user's behalf.

**Arguments**

- ``project_id`` (int): the app's id.
- ``run_id`` (int): the id of the ``OrchestrationRun``.

.. code-block:: python

    app_team_cancelled.send(sender=cancel_latest_run, project_id=project.pk, run_id=run_id)
"""

# An app's own database.

app_database_script_approved = Signal()
"""
Sent when the user approves an SQL script, which a worker then runs.

**Arguments**

- ``project_id`` (int): the app's id.
- ``script_id`` (int): the id of the ``DatabaseScript``, whose status records the outcome.

.. code-block:: python

    app_database_script_approved.send(sender=DatabaseTools, project_id=project.pk, script_id=script_id)
"""

# Exporting an app and removing it from the platform (Deboard).

app_deboard_initiated = Signal()
"""
Sent when the user requests a downloadable archive of an app.

**Arguments**

- ``project_id`` (int): the app's id.
- ``pack_id`` (str): the id of the archive.

.. code-block:: python

    app_deboard_initiated.send(sender=begin_pack, project_id=project.pk, pack_id=pack_id)
"""

app_deboard_succeeded = Signal()
"""
Sent when a worker has built the archive.

**Arguments**

- ``project_id`` (int): the app's id.
- ``pack_id`` (str): the id of the archive.
- ``size_bytes`` (int): the size of the archive, in bytes.

.. code-block:: python

    app_deboard_succeeded.send(
        sender=build_app_deboard_pack, project_id=project.pk, pack_id=pack_id, size_bytes=size_bytes
    )
"""

app_deboard_failed = Signal()
"""
Sent when a worker fails to build the archive.

**Arguments**

- ``project_id`` (int): the app's id.
- ``pack_id`` (str): the id of the archive.
- ``error`` (str): the name of the exception's class.

.. code-block:: python

    app_deboard_failed.send(sender=build_app_deboard_pack, project_id=project.pk, pack_id=pack_id, error=error)
"""

app_deboard_downloaded = Signal()
"""
Sent when the user obtains the archive's download link.

The link itself is never included in a signal.

**Arguments**

- ``project_id`` (int): the app's id.
- ``pack_id`` (str): the id of the archive.

.. code-block:: python

    app_deboard_downloaded.send(sender=mark_downloaded, project_id=project.pk, pack_id=pack_id)
"""

app_removal_initiated = Signal()
"""
Sent when the user begins to delete the resources that an app created on the platform.

**Arguments**

- ``project_id`` (int): the app's id.

.. code-block:: python

    app_removal_initiated.send(sender=remove_app, project_id=project.pk)
"""

app_removal_succeeded = Signal()
"""
Sent when all of the resources that an app created have been deleted.

**Arguments**

- ``project_id`` (int): the app's id.
- ``count`` (int): the number of resources that were deleted.

.. code-block:: python

    app_removal_succeeded.send(sender=remove_app, project_id=project.pk, count=count)
"""

app_removal_failed = Signal()
"""
Sent when resources are not deleted, because others depend on them or because the app was not downloaded first.

**Arguments**

- ``project_id`` (int): the app's id.
- ``count`` (int): the number of resources that were not deleted.

.. code-block:: python

    app_removal_failed.send(sender=remove_app, project_id=project.pk, count=count)
"""

# Initializing App Builder on a platform. These signals have no ``project_id`` argument.

app_builder_initialization_initiated = Signal()
"""
Sent when ``manage.py initialize_app_builder`` begins to apply App Builder's own manifests.

.. code-block:: python

    app_builder_initialization_initiated.send(sender=Command)
"""

app_builder_initialization_succeeded = Signal()
"""
Sent when App Builder's own manifests have been applied, and it is ready for use.

**Arguments**

- ``count`` (int): the number of manifests that were applied.

.. code-block:: python

    app_builder_initialization_succeeded.send(sender=Command, count=count)
"""

app_builder_initialization_failed = Signal()
"""
Sent when one or more of App Builder's own manifests fail to apply.

**Arguments**

- ``count`` (int): the number of manifests that failed, or 0 if none were attempted.

.. code-block:: python

    app_builder_initialization_failed.send(sender=Command, count=count)
"""

__all__ = [
    "app_apply_failed",
    "app_apply_initiated",
    "app_apply_recorded",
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
    "app_folder_changed",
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
