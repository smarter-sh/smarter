"""
Apply the manifests of the resources that Smarter App Builder is made of (ADR-052).

They are in this repository, in ``smarter/apps/frontoffice/appbuilder/data/manifests/``: App Builder's LLMClient, the
MCPClient with which it reads Smarter's documentation, its web search, and its Guardrails. ``manage.py initialize_platform`` runs this
command, for the Smarter admin, whose resources every account may use.
"""

import copy
from dataclasses import replace

from django.core.management.base import CommandError

from smarter.apps.backoffice.api.repositories.loader import (
    RepositoryLoader,
    RepositoryManifest,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.annotation.validation import AnnotationsMap
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.core.secret.utils import usable_secret
from smarter.apps.frontoffice.appbuilder.const import MANIFESTS_FOLDER
from smarter.apps.frontoffice.appbuilder.signals import (
    app_builder_initialization_failed,
    app_builder_initialization_initiated,
    app_builder_initialization_succeeded,
)
from smarter.common.conf import smarter_settings
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)

SOURCE_REPOSITORY_URL = "https://github.com/smarter-sh/smarter"
"""The repository that holds the manifests, which each resource is annotated with."""

MANIFESTS_PATH = "smarter/smarter/apps/frontoffice/appbuilder/data/manifests"
"""The manifests' folder in that repository."""


class Command(RepositoryLoader):
    """
    Django manage.py initialize_app_builder command.

    It finds, orders and applies the manifests as ``manage.py load_from_github`` does a repository's. Applying is
    idempotent, so it also gives App Builder the provider and model that the operator chose since.
    """

    help = "Apply the manifests of Smarter App Builder's own resources, as the Smarter admin."

    def add_arguments(self, parser):
        """Add the arguments."""
        parser.add_argument(
            "--username",
            type=str,
            default=smarter_settings.platform_admin_username,
            help="The user of the Smarter account who will own the resources.",
        )

    def source_annotations(self, path: str) -> AnnotationsMap:
        """
        Return the annotations that say where a resource came from.

        :param path: The manifest's file, relative to the manifests' folder.
        :returns: The repository, and the file's path in it.
        """
        annotations = super().source_annotations(f"{MANIFESTS_PATH}/{path}")
        return annotations

    def without_missing_search(self, item: RepositoryManifest, owner: UserProfile) -> RepositoryManifest:
        """
        Return a manifest that applies on a platform without a Brave Search api key.

        App Builder's WebsearchPlugin searches the web, which takes the key, and reads web pages, which takes none. On a
        platform without the key's Secret, the plugin reads pages only. Running this command again, once the
        Secret exists, adds the search.

        :param item: The manifest.
        :param owner: The user profile that will own the resource, who must be able to use the Secret.
        :returns: A copy without ``spec.websearchData.search`` if its Secret doesn't exist, or the manifest itself.
        """
        if item.error or item.kind != SAMKinds.WEBSEARCH_PLUGIN.value:
            return item
        search = item.manifest["spec"]["websearchData"]["search"]
        secret_name = search["apiKey"]
        if usable_secret(secret_name, owner.user) is not None:
            return item
        logger.warning(
            "App Builder can't search the web, only read its pages, until the Secret %s exists.", secret_name
        )
        manifest = copy.deepcopy(item.manifest)
        del manifest["spec"]["websearchData"]["search"]
        pages_only = replace(item, manifest=manifest)
        return pages_only

    def handle(self, *args, **options):
        """
        Apply the manifests.

        :param args: Unused.
        :param options: The parsed command line options.
        :raises CommandError: If the user isn't of the Smarter account, or a manifest failed to apply.
        """
        self.handle_begin()
        app_builder_initialization_initiated.send(sender=self.__class__)
        username = options["username"]
        profiles = UserProfile.objects.select_related("user", "account")
        owner = profiles.filter(user__username=username, account__account_number=SMARTER_ACCOUNT_NUMBER).first()
        if owner is None:
            app_builder_initialization_failed.send(sender=self.__class__, count=0)
            message = f"User {username} does not belong to account {SMARTER_ACCOUNT_NUMBER}."
            self.handle_completed_failure(msg=message)
            raise CommandError(message)
        self.url = SOURCE_REPOSITORY_URL
        self.user_profile = owner
        manifests: list[RepositoryManifest] = []
        for item in self.find_manifests(MANIFESTS_FOLDER):
            manifest = self.without_missing_search(item, owner)
            manifests.append(manifest)
        failed = self.apply_manifests(manifests, owner)
        if failed:
            app_builder_initialization_failed.send(sender=self.__class__, count=len(failed))
            message = "App Builder's manifests failed to apply:\n" + "\n".join(failed)
            self.handle_completed_failure(msg=message)
            raise CommandError(message)
        app_builder_initialization_succeeded.send(sender=self.__class__, count=len(manifests))
        self.handle_completed_success()
