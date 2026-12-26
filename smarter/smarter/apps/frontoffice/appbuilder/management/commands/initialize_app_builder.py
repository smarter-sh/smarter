"""
Installing App Builder: how a platform gets the resources that make up App Builder (ADR-052).

App Builder is built from Smarter's own resources, whose manifests are in
``smarter/apps/frontoffice/appbuilder/data/manifests/``, in this repository:

- the LLMClient that users talk to;
- the Orchestrator and the LLMClients of App Builder's team;
- the MCPClient that provides access to Smarter's documentation;
- the WebsearchPlugin, which searches the web and reads web pages;
- the Guardrails.

``manage.py initialize_app_builder`` applies the manifests on behalf of the Smarter admin, whose resources are available
to every account. ``manage.py initialize_platform`` runs the command. Until the command has run, the page of a project
displays a message that App Builder is not set up.

**A platform without a search key**

Web search requires a key for the Brave Search API, which not every platform has. If the Secret with the key does not
exist, :meth:`Command.without_missing_search` removes the search from the WebsearchPlugin's manifest, and App Builder
can only read web pages. To enable the search later, create the Secret, and run the command again.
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
"""The URL of the repository that contains the manifests, which is recorded in each resource's annotations."""

MANIFESTS_PATH = "smarter/smarter/apps/frontoffice/appbuilder/data/manifests"
"""The path of the manifests' directory in that repository."""


class Command(RepositoryLoader):
    """
    The ``manage.py initialize_app_builder`` command, which creates or updates App Builder's own resources.

    The command discovers, orders and applies the manifests in the same way as ``manage.py load_from_github``. It is
    idempotent. Running it again also updates App Builder's resources if the operator has since chosen a different
    provider or model.
    """

    help = "Apply the manifests of Smarter App Builder's own resources, as the Smarter admin."

    def add_arguments(self, parser):
        """
        Add the command-line arguments.

        :param parser: The argument parser.
        """
        parser.add_argument(
            "--username",
            type=str,
            default=smarter_settings.platform_admin_username,
            help="The user of the Smarter account who will own the resources.",
        )

    def source_annotations(self, path: str) -> AnnotationsMap:
        """
        Return the annotations that record the origin of a resource.

        :param path: The manifest's path, relative to the manifests' directory.
        :returns: Annotations with the repository, and the manifest's path in it.
        """
        annotations = super().source_annotations(f"{MANIFESTS_PATH}/{path}")
        return annotations

    def without_missing_search(self, item: RepositoryManifest, owner: UserProfile) -> RepositoryManifest:
        """
        Remove the web search from the WebsearchPlugin's manifest if the platform has no Brave Search API key.

        The plugin provides web search, which requires the key, and reading of web pages, which does not. If the Secret
        that stores the key does not exist, the plugin is applied without web search. Run this command again after
        creating the Secret to enable it.

        :param item: The manifest.
        :param owner: The user profile that will own the resource, and that must have access to the Secret.
        :returns: The manifest itself, or a copy without ``spec.websearchData.search`` if the Secret does not exist.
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
        :param options: The parsed command-line options.
        :raises CommandError: If the user does not belong to the Smarter account, or if a manifest could not be applied.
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
