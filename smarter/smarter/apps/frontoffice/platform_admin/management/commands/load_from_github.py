"""
Apply every Smarter manifest in a GitHub repository, in the order of their dependencies.

``manage.py initialize_platform`` and ``manage.py initialize_account`` load two repositories with
this command:

- `smarter-sh/example-manifests <https://github.com/smarter-sh/example-manifests>`__, the
  community-supported collection of example manifests, one folder per kind: the platform's example
  Guardrails, MCPClients, LLMHosts, Proxies, Vectorstores, plugins, LLMClients, Budgets and more.
- `smarter-sh/stackademy <https://github.com/smarter-sh/stackademy>`__, the Secrets, Connections,
  plugins, LLMClients and Budget of a fictional code academy.

A repository may also hold scripts, in its ``scripts/`` folder, which run before or after its
manifests are applied: see :mod:`smarter.apps.backoffice.api.repositories.scripts`.

The command adds its arguments and its ``handle()`` to
:class:`~smarter.apps.backoffice.api.repositories.loader.RepositoryLoader`, which finds, orders and applies
the manifests. The web console's Apply page applies a repository with the same loader, as a user
may: see :mod:`smarter.apps.backoffice.api.repositories.apply`.
"""

import os
import shutil
import tempfile
from typing import Optional

from django.core.management.base import CommandError

from smarter.apps.backoffice.api.repositories.loader import RepositoryLoader
from smarter.apps.backoffice.api.repositories.owners import (
    load_owners_config,
)
from smarter.apps.backoffice.api.repositories.scripts import (
    SCRIPT_STAGE_POST,
    SCRIPT_STAGE_PRE,
    SCRIPTS_CONFIG,
    SCRIPTS_FOLDER,
    RepositoryScriptsConfig,
    load_scripts_config,
    scripts_config_path,
)
from smarter.apps.core.account.caching import get_cached_admin_user_for_account
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)


class Command(RepositoryLoader):
    """
    Django manage.py load_from_github command.

    Clones a public GitHub repository and applies each Smarter manifest in it, as a user, through
    the same brokers as the ``apply`` api. The repository's folders are only for people: the
    manifests are applied in the order of their kinds' dependencies, :meth:`SAMKinds.apply_order() <smarter_types.kinds.SAMKinds.apply_order>`, so
    that a Connection exists before the plugin that uses it, a plugin before the LLMClient that
    lists it, and so on. Within a kind, they are applied in the order of their paths, except that an
    LLMClient comes after the LLMClients that its ``agents`` ask.

    - A manifest is a ``*.yaml``, ``*.yml`` or ``*.yaml.tpl`` file whose ``apiVersion`` is a Smarter
      api version. Other files, and hidden files and folders, e.g. ``.github/`` and
      ``.pre-commit-config.yaml``, are ignored.
    - A repository's ``.smarterignore`` lists, with gitignore-style patterns, the files that are never
      applied, e.g. ``/scripts/`` for its scripts, or ``/tutorials/`` for the manifests that a tutorial's
      readers build themselves.
    - A manifest template, ``*.yaml.tpl``, is filled in with this platform's scheme and domain, e.g.
      the Stackademy ApiConnection, whose ``baseUrl`` is the platform that applies it.
    - An LLMClient that exists keeps its ``deployed`` value, and an LLMClient that needs an extension
      that is not installed is skipped.
    - A Budget whose manifest lists no ``spec.resources`` is created detached, once. If it exists, it
      is left as it is: applying the manifest again would detach it from the resources that a
      superuser has since attached it to, and undo their changes.
    - ``--deploy`` deploys each LLMClient that is not deployed, and deploys again one whose domain was
      never verified, or failed to verify.
    - The repository's top-level ``scripts/`` folder holds no manifests. ``--run_scripts`` runs the
      scripts that its ``scripts/scripts.yaml`` lists: the ``pre`` ones before any manifest is
      applied, and the ``post`` ones after every manifest is applied and the LLMClients deployed. Only
      ``manage.py initialize_platform`` passes it. See :mod:`smarter.apps.backoffice.api.repositories.scripts`.
    - ``--include_kind`` applies only the manifests of the kinds that it names, e.g. the plugins and
      LLMClients of which each account gets its own copy. ``--exclude_kind`` skips the manifests of a
      kind, e.g. a Budget, which only a superuser may apply, and which applies to the platform rather
      than to one account.
    - ``--skip_missing_references`` skips, with a warning, a manifest that names a resource that this
      platform doesn't have, e.g. an MCPClient whose credentials Secret no operator has created: the
      broker raises :class:`~smarter.lib.manifest.broker.SAMBrokerNotFoundError`. It is applied by a
      later load, once the resource exists. ``manage.py initialize_platform`` and ``manage.py
      initialize_account`` pass it for the example manifests, some of which need a Secret of a
      third-party service, and not for Stackademy, which brings its own Secrets.
    - Each resource is annotated with where it came from: the repository
      (``smarter.sh/source-repository``), the manifest's file in it (``smarter.sh/source-path``) and
      the commit (``smarter.sh/source-commit``), added to the manifest's own annotations. An annotation
      selector then finds every resource of a repository, e.g.
      ``smarter.sh/source-repository=https://github.com/smarter-sh/stackademy``.
    - One manifest or script that fails doesn't stop the rest. The command fails at the end, with the
      list of what failed, and also when the repository holds no manifest at all, or its
      ``scripts/scripts.yaml`` is not valid.

    The owner is ``--username``, or the admin of the account ``--account_number``. Applying is
    idempotent: a resource that exists is updated.
    """

    help = (
        "Apply every Smarter manifest in a public GitHub repository, in the order of their dependencies, "
        "e.g. https://github.com/smarter-sh/example-manifests."
    )

    def add_arguments(self, parser):
        """
        Add the options that say which repository to load, as whom, and which of its manifests and scripts.

        :param parser: The command's parser.
        """
        parser.add_argument("-u", "--url", type=str, help="The url of a public GitHub repository.")
        parser.add_argument(
            "-a",
            "--account_number",
            type=str,
            default=None,
            help="The account whose admin will own the resources, unless --username is given.",
        )
        parser.add_argument("--username", type=str, default=None, help="The user who will own the resources.")
        parser.add_argument(
            "--deploy", action="store_true", help="Deploy each of the repository's LLMClients that is not deployed."
        )
        parser.add_argument(
            "--run_scripts",
            action="store_true",
            help=(
                f"Run the scripts that the repository's {SCRIPTS_FOLDER}/{SCRIPTS_CONFIG} lists, before and after "
                "applying the manifests. They run as the database server's administrator."
            ),
        )
        parser.add_argument(
            "--include_kind",
            action="append",
            default=[],
            choices=sorted(SAMKinds.all()),
            help="Apply only the manifests of this kind. May be given more than once.",
        )
        parser.add_argument(
            "--exclude_kind",
            action="append",
            default=[],
            choices=sorted(SAMKinds.all()),
            help="Skip the manifests of this kind. May be given more than once.",
        )
        parser.add_argument(
            "--skip_missing_references",
            action="store_true",
            help=(
                "Skip, with a warning, a manifest that names a resource that this platform doesn't have, e.g. a "
                "Secret that no one has created, rather than fail."
            ),
        )
        parser.add_argument("--verbose", action="store_true", help="Print the output of each apply.")

    def get_user_profile(self, account_number: Optional[str], username: Optional[str]) -> UserProfile:
        """
        Return the owner of the resources: ``username``'s profile in ``account_number``, or else the admin of the account.

        A user may belong to several accounts, e.g. the Smarter admin, whom each new account adds, so with both,
        the profile is the user's in that account.

        It is the user profile that ``manage.py apply_manifest`` applies the manifests as.

        :param account_number: The account whose admin owns the resources, if no ``username``.
        :param username: The user who owns the resources.
        :returns: The owner.
        :raises SmarterValueError: If neither is given, or the account or user does not exist.
        """
        if username:
            try:
                user = User.objects.get(username=username)
            except User.DoesNotExist as e:
                raise SmarterValueError(f"User {username} does not exist.") from e
            if account_number:
                # the user's profile in that account: a user, e.g. the Smarter admin, may belong to several.
                profile = UserProfile.objects.filter(user=user, account__account_number=account_number).first()
                if profile is None:
                    raise SmarterValueError(f"User {username} does not belong to account {account_number}.")
                return profile
        elif account_number:
            try:
                account = Account.get_cached_object(invalidate=False, account_number=account_number)
            except Account.DoesNotExist as e:
                raise SmarterValueError(f"Account {account_number} does not exist.") from e
            user = get_cached_admin_user_for_account(account=account)  # type: ignore[arg-type]
        else:
            raise SmarterValueError("username and/or account_number is required.")
        return UserProfile.get_cached_object(user=user)  # type: ignore[arg-type,return-value]

    def _scripts_config(self, local_path: str, run_scripts: bool) -> Optional[RepositoryScriptsConfig]:
        """
        Return the repository's configuration of its scripts, if the command runs them.

        :param local_path: The repository's clone.
        :param run_scripts: The ``--run_scripts`` option.
        :returns: The configuration of ``scripts/scripts.yaml``, or None when the scripts don't run.
            The command says so, then, if the repository has scripts.
        """
        scripts_config: Optional[RepositoryScriptsConfig] = None
        if run_scripts:
            scripts_config = load_scripts_config(local_path)
        elif os.path.isfile(scripts_config_path(local_path)):
            self.stdout.write(f"Skipped the scripts of {SCRIPTS_FOLDER}/{SCRIPTS_CONFIG}: --run_scripts is not set.")
        return scripts_config

    def _raise_for_failures(self, failed_scripts: list[str], failed: list[str], manifest_count: int) -> None:
        """
        Fail the command if any of the repository's scripts or manifests failed.

        :param failed_scripts: The failures of the scripts, one line each.
        :param failed: The failures of the manifests, one line each.
        :param manifest_count: The number of manifests that were applied.
        :raises CommandError: If anything failed, with each failure in its message.
        """
        problems: list[str] = []
        if failed_scripts:
            problems.append(f"{len(failed_scripts)} of the scripts of {self.url} failed:\n" + "\n".join(failed_scripts))
        if failed:
            problems.append(
                f"{len(failed)} of the {manifest_count} manifests of {self.url} failed:\n" + "\n".join(failed)
            )
        if problems:
            msg = "\n".join(problems)
            self.handle_completed_failure(msg=msg)
            raise CommandError(msg)

    def handle(self, *args, **options):
        """Clone the repository, apply its manifests, and delete the clone."""
        self.handle_begin()
        self.verbose = bool(options.get("verbose"))
        self.skip_missing_references = bool(options.get("skip_missing_references"))
        included: list[str] = options.get("include_kind") or []
        excluded: list[str] = options.get("exclude_kind") or []
        try:
            self.url = options.get("url")  # type: ignore[assignment]
            self.user_profile = self.get_user_profile(options.get("account_number"), options.get("username"))
        except SmarterValueError as e:
            self.handle_completed_failure(msg=str(e))
            raise
        logger.debug(
            "applying the manifests of %s as %s.",
            self.url,
            self.user_profile.user,
        )

        local_path = tempfile.mkdtemp(prefix="load_from_github-")
        try:
            self.clone_repo(local_path)
            self.commit = self.head_commit(local_path)
            self.owners_config = load_owners_config(local_path)
            scripts_config = self._scripts_config(local_path, bool(options.get("run_scripts")))
            failed_scripts = self.run_scripts(local_path, scripts_config, SCRIPT_STAGE_PRE, self.user_profile)
            manifests = self.select_manifests(self.find_manifests(local_path), included, excluded)
            failed = self.apply_manifests(manifests, self.user_profile, deploy=bool(options.get("deploy")))
            failed_scripts += self.run_scripts(local_path, scripts_config, SCRIPT_STAGE_POST, self.user_profile)
        # pylint: disable=broad-except
        except Exception as e:
            self.handle_completed_failure(msg=f"Failed to load {self.url}: {e}")
            raise CommandError(f"Failed to load {self.url}: {e}") from e
        finally:
            shutil.rmtree(local_path, ignore_errors=True)

        if not manifests:
            msg = f"{self.url} holds no Smarter manifest" + (
                f" of the kinds {', '.join(included)}." if included else "."
            )
            self.handle_completed_failure(msg=msg)
            raise CommandError(msg)
        self._raise_for_failures(failed_scripts, failed, len(manifests))
        applied = len(manifests) - len(self.skipped)
        self.stdout.write(
            self.style.SUCCESS(
                f"Applied the {applied} manifests of {self.url}"
                + (
                    f", and skipped {len(self.skipped)} that name a resource that doesn't exist."
                    if self.skipped
                    else "."
                )
            )
        )
        self.handle_completed_success()
