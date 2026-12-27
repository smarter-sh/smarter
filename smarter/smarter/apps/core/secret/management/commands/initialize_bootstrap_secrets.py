"""
The ``initialize_bootstrap_secrets`` command: a new platform receives the credentials that it starts with.

A platform needs some credentials before anybody can sign in to enter them, such as the API keys of its built-in LLM
providers. The operator puts each one into a file, in a folder that only the installation can read. This command turns
every file into a Secret of the platform's administrator (issue #1099).

Usage::

    python manage.py initialize_bootstrap_secrets [--folder <folder>]

**How it works**

For example, the folder contains the file ``openai_api_key``, whose text is the key:

1. ``manage.py initialize_platform``, which runs on every deployment, calls this command.
2. :func:`bootstrap_files` finds the file, and :func:`read_value` reads its text.
3. :func:`save_secret` creates the Secret ``openai_api_key``, with the text as its encrypted value.
4. The commands that ``initialize_platform`` calls next, such as ``initialize_providers``, find the key in that
   Secret, as every service does.
5. On the next deployment, the command finds the Secret, and saves it only if the text of the file has changed.

**Where the folder is**

It is ``smarter_settings.bootstrap_secrets_dir``, unless ``--folder`` names another. On Kubernetes, the Kubernetes
Secret ``smarter-bootstrap-secrets`` is mounted there, in the init Job only. Locally, it is the repository's
``bootstrap-secrets/``, mounted in the ``smarter-api`` container only.

**Rules**

- A key has one source, its Smarter Secret, and never travels as an environment variable.
- The command has no list of names. Every file in the folder becomes a Secret of the same name.
- The file wins. If somebody changes the value of such a Secret on the platform, the next deployment restores that of
  the file.
- Removing a file doesn't delete its Secret.
- Only names are logged, never a value.
"""

import os
from typing import Optional

from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.secret.models import Secret
from smarter.common.conf import smarter_settings
from smarter.common.conf.env import is_missing_value
from smarter.lib import logging
from smarter.lib.django.management.base import SmarterCommand

logger = logging.getSmarterLogger(__name__)

DESCRIPTION = "Created from the platform's bootstrap secrets by manage.py initialize_bootstrap_secrets."
"""The description of each Secret that the command creates, which tells a user where the Secret comes from."""

CREATED = "created"
UPDATED = "updated"
UNCHANGED = "unchanged"
SKIPPED = "skipped"


def bootstrap_files(folder: str) -> list[str]:
    """
    Return the names of the files in the folder that are Secrets.

    They are the regular files whose name doesn't start with a dot.

    A Kubernetes Secret that is mounted as a volume also contains ``..data`` and a folder named after a timestamp,
    which hold the files that the visible names link to. They are left out.

    :param folder: The folder.
    :returns: The names of the files, sorted, or an empty list if the folder doesn't exist.
    """
    if not os.path.isdir(folder):
        return []
    names = []
    for name in sorted(os.listdir(folder)):
        if name.startswith("."):
            continue
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            continue
        names.append(name)
    return names


def read_value(path: str) -> Optional[str]:
    """
    Return the text of a file, without the whitespace around it.

    :param path: The file.
    :returns: The value, or None if the file is empty, or contains a placeholder such as ``SET-ME-PLEASE``.
    """
    with open(path, encoding="utf-8") as f:
        text = f.read()
    value = text.strip()
    if not value or is_missing_value(value):
        return None
    return value


def save_secret(name: str, path: str, user_profile: UserProfile) -> str:
    """
    Create or update the Secret of one file.

    An existing Secret keeps its description, and is saved only if its value differs.

    :param name: The Secret's name, which is the name of the file.
    :param path: The file that contains the value.
    :param user_profile: The Secret's owner.
    :returns: What was done: ``CREATED``, ``UPDATED``, ``UNCHANGED``, or ``SKIPPED`` if the file is empty or contains
        a placeholder.
    :raises SmarterValueError: If the value of the existing Secret can't be decrypted.
    """
    value = read_value(path)
    if value is None:
        return SKIPPED
    secret = Secret.objects.filter(name=name, user_profile=user_profile).first()
    if secret is None:
        Secret.objects.create(
            name=name,
            user_profile=user_profile,
            description=DESCRIPTION,
            encrypted_value=Secret.encrypt(value),
        )
        return CREATED
    # Fernet gives a new ciphertext each time, so only a changed value is saved: every deploy runs this.
    if secret.get_secret(update_last_accessed=False) == value:
        return UNCHANGED
    secret.encrypted_value = Secret.encrypt(value)
    secret.save()
    return UPDATED


class Command(SmarterCommand):
    """
    Creates or updates the platform administrator's Secrets, from a folder that contains one file for each.

    ``initialize_platform`` calls it on every deployment. An operator can also run it alone, after changing a file.

    **Parameters**

    - ``--folder``: the folder of files. The default is ``smarter_settings.bootstrap_secrets_dir``.

    The command logs which Secrets it created, updated, left unchanged and skipped, and which failed. A Secret that
    can't be saved doesn't prevent the others from being saved, and the command still ends successfully. A folder that
    is empty or missing isn't an error.
    """

    help = "Create or update the Smarter admin's Secrets from a folder of files, one per Secret, named after it."

    def add_arguments(self, parser):
        """
        Add the ``--folder`` option.

        :param parser: The command's argument parser.
        """
        parser.add_argument(
            "--folder",
            default=None,
            help="The folder of files. smarter_settings.bootstrap_secrets_dir by default.",
        )

    def handle(self, *args, **options):
        """
        Create the Secret of each file, update the ones whose value changed, and leave the others alone.

        If a file can't be read or saved, only the type of the error is logged, because its message may contain the
        value.

        :param args: Positional arguments (unused).
        :param options: The parsed options: ``folder``.
        """
        self.handle_begin()
        folder = options.get("folder") or smarter_settings.bootstrap_secrets_dir
        names = bootstrap_files(folder)
        if not names:
            self.handle_completed_success(msg=f"No bootstrap secrets in {folder}: nothing to create.")
            return
        user_profile = smarter_cached_objects.smarter_admin_user_profile
        created = []
        updated = []
        unchanged = []
        skipped = []
        failed = []
        for name in names:
            try:
                outcome = save_secret(name, os.path.join(folder, name), user_profile)
            # pylint: disable=broad-except
            except Exception as e:
                # one key that can't be read or saved doesn't keep the others from the platform. Only the error's
                # type is logged: its message may hold the value.
                logger.error("failed to create the Secret %s: %s", name, type(e).__name__)
                failed.append(name)
                continue
            if outcome == CREATED:
                created.append(name)
            elif outcome == UPDATED:
                updated.append(name)
            elif outcome == UNCHANGED:
                unchanged.append(name)
            else:
                skipped.append(name)
        logger.info(
            "bootstrap secrets from %s: created %s, updated %s, unchanged %s, skipped (empty) %s, failed %s",
            folder,
            ", ".join(created) or "none",
            ", ".join(updated) or "none",
            ", ".join(unchanged) or "none",
            ", ".join(skipped) or "none",
            ", ".join(failed) or "none",
        )
        self.handle_completed_success(
            msg=f"Bootstrap secrets: {len(created)} created, {len(updated)} updated, {len(unchanged)} unchanged, "
            f"{len(failed)} failed."
        )
