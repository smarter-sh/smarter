"""
Apply the manifests of the resources that Smarter App Builder is made of (ADR-052).

They are in this repository, in ``smarter/apps/frontoffice/appbuilder/data/manifests/``: App Builder's LLMClient, the
MCPClient with which it reads Smarter's documentation, its web search, and its Guardrails. ``manage.py initialize_platform`` runs this
command, for the Smarter admin, whose resources every account may use.
"""

from django.core.management.base import CommandError

from smarter.apps.backoffice.api.repositories.loader import RepositoryLoader
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.annotation.validation import AnnotationsMap
from smarter.apps.frontoffice.appbuilder.const import MANIFESTS_FOLDER
from smarter.apps.frontoffice.appbuilder.signals import (
    app_builder_initialization_failed,
    app_builder_initialization_initiated,
    app_builder_initialization_succeeded,
)
from smarter.common.conf import smarter_settings
from smarter.common.const import SMARTER_ACCOUNT_NUMBER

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
        manifests = self.find_manifests(MANIFESTS_FOLDER)
        failed = self.apply_manifests(manifests, owner)
        if failed:
            app_builder_initialization_failed.send(sender=self.__class__, count=len(failed))
            message = "App Builder's manifests failed to apply:\n" + "\n".join(failed)
            self.handle_completed_failure(msg=message)
            raise CommandError(message)
        app_builder_initialization_succeeded.send(sender=self.__class__, count=len(manifests))
        self.handle_completed_success()
