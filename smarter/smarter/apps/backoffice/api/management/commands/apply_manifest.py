# pylint: disable=W0613
"""
``manage.py apply_manifest``: apply one Smarter manifest, from a file or from the command line.

It does what ``smarter apply`` does, in this process rather than over HTTP, so it needs no API key.
:class:`~smarter.apps.backoffice.api.repositories.loader.RepositoryLoader` calls it for each manifest of a repository.
"""

import os
from typing import Optional

from django.core.management import CommandError
from django.test import RequestFactory

from smarter.apps.backoffice.api.utils import loggable_manifest
from smarter.apps.backoffice.api.v1.cli.brokers import Brokers
from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.core.manifest.broker import AbstractBroker
from smarter.apps.core.platform.sam.apps import kind_is_enabled
from smarter.common.exceptions import SmarterValueError
from smarter.common.utils import mask_email
from smarter.lib import logging
from smarter.lib.django.management.base import SmarterCommand
from smarter.lib.manifest.parsing import parse_manifest

HERE = os.path.abspath(os.path.dirname(__file__))
"""The folder of this module."""

logger = logging.getSmarterLogger(__name__)


class Command(SmarterCommand):
    """
    Apply a manifest, as a user, with the broker of the manifest's kind.

    .. code-block:: console

        python manage.py apply_manifest --filespec=my-llmclient.yaml --username=admin
        python manage.py apply_manifest --filespec=hr-assistant.yaml --username=hr_admin --account_number=2718-2818-0001

    The command parses the manifest, YAML or JSON, finds the broker of its kind, and calls the broker's ``apply()`` with
    a request that is made to look as if the user had sent it. The broker checks the user's permissions, as it does for
    a request to the api. A manifest whose kind is disabled on this platform is skipped, and the command succeeds.

    A user, profile or broker that doesn't exist fails the command with a message. An apply that the broker refuses is
    logged, with the manifest and the response, and raises :class:`~django.core.management.CommandError`. The content of
    a Secret's manifest is never logged. See :class:`~smarter.apps.core.manifest.broker.AbstractBroker`.
    """

    help = "Apply a Smarter manifest."
    _data: Optional[str] = None
    filespec: Optional[str] = None
    manifest: Optional[str] = None
    user: Optional[User] = None

    @property
    def data(self) -> str:
        """
        Return the manifest's text, from ``--manifest``, or else from the file of ``--filespec``.

        The file is read once.

        :returns: The text, as YAML or JSON. It is not validated.
        :raises SmarterValueError: If the file doesn't exist, or neither option gives a manifest.
        """

        if self._data is None:
            if self.manifest:
                logger.debug("using manifest provided on command line.")
                self._data = self.manifest
            elif self.filespec:
                try:
                    with open(self.filespec, encoding="utf-8") as file:
                        self._data = file.read()
                    logger.debug("using manifest from file: %s", self.filespec)
                except FileNotFoundError as e:
                    raise SmarterValueError(f"File not found: {self.filespec}") from e
            if not self._data:
                raise SmarterValueError("Provide either a filespec or a manifest.")
        return self._data

    def add_arguments(self, parser):
        """
        Add the options that name the manifest, and the user and account that apply it.

        :param parser: The command's argument parser.
        """
        parser.add_argument(
            "--filespec",
            type=str,
            nargs="?",
            help="relative path a Smarter manifest file (e.g. smarter/llm-clients/llmclient-example.yaml in a clone of https://github.com/smarter-sh/example-manifests).",
        )
        parser.add_argument(
            "--manifest",
            type=str,
            nargs="?",
            help="a Smarter manifest in yaml or json format.",
        )
        parser.add_argument(
            "--username",
            type=str,
            default=None,
            help="Username of the admin user to use when applying the manifest.",
        )
        parser.add_argument(
            "--account_number",
            type=str,
            default=None,
            help=(
                "The account in which to apply the manifest, as the user's profile in it. Without it, the user's "
                "first profile, which is ambiguous for a user who belongs to several accounts."
            ),
        )
        parser.add_argument(
            "--verbose",
            # a flag: with type=bool, any value, even False, turned verbose output on.
            action="store_true",
            default=False,
            help="Enable verbose output.",
        )

    def get_user_profile(self, username: Optional[str], account_number: Optional[str]) -> Optional[UserProfile]:
        """
        Return the user profile that applies the manifest, and set ``self.user``.

        :param username: The ``--username`` option.
        :param account_number: The ``--account_number`` option, for a user who belongs to several accounts.
        :returns: The profile, or None after reporting the failure, if there is no such user or profile.
        """
        if not isinstance(username, str) or not username.strip():
            self.handle_completed_failure(msg="No username provided.")
            return None

        try:
            self.user = User.objects.get(username=username.strip())
        except User.DoesNotExist as e:
            self.handle_completed_failure(e, msg=f"User '{username}' does not exist.")
            return None

        if account_number:
            # a user, e.g. the Smarter admin, or a department's administrator, may belong to several accounts.
            user_profile = UserProfile.objects.filter(user=self.user, account__account_number=account_number).first()
        else:
            user_profile = UserProfile.get_cached_object(user=self.user)
        if not isinstance(user_profile, UserProfile):
            self.handle_completed_failure(msg="No admin user profile found.")
            return None
        return user_profile

    def handle(self, *args, **options):
        """
        Apply the manifest, and report the result.

        :param args: Unused.
        :param options: The parsed options: ``filespec`` or ``manifest``, ``username``, ``account_number`` and
            ``verbose``.
        :raises SmarterValueError: If there is no manifest, or its file doesn't exist.
        :raises CommandError: If the broker returns no response, or one whose status is not 200.
        """
        self.handle_begin()

        self.filespec = options.get("filespec")
        self.manifest = options.get("manifest")
        username = options.get("username")
        verbose = options.get("verbose", False)

        logger.debug(
            "handle called with filespec=%s, manifest=%s, username=%s",
            self.filespec,
            loggable_manifest(self.manifest),
            mask_email(username),
        )

        user_profile = self.get_user_profile(username, options.get("account_number"))
        if user_profile is None:
            return

        logger.debug("applying manifest")

        manifest = parse_manifest(self.data)
        factory = RequestFactory()
        fake_request = factory.post("/fake-url/", data=manifest, content_type="application/json")
        fake_request.user = user_profile.user

        kind = manifest.get("kind")
        if not isinstance(kind, str):
            self.handle_completed_failure(msg="Unable to determine manifest kind.")
            return
        BrokerClass = Brokers.get_broker(kind)
        if BrokerClass is None or not issubclass(BrokerClass, AbstractBroker):
            self.handle_completed_failure(msg=f"No broker found for manifest kind: {kind}")
            return
        if not kind_is_enabled(kind):
            # e.g. an example manifest, from initialize_platform, of a kind that this platform has disabled.
            logger.info("skipping the %s manifest: its kind is disabled on this platform.", kind)
            self.handle_completed_success()
            return

        broker = BrokerClass(request=fake_request, manifest=manifest, user_profile=user_profile)
        response = broker.apply(request=fake_request)

        if response and response.status_code == 200:
            if verbose:
                logger.debug("manifest applied successfully")
            else:
                logger.debug("manifest applied successfully")
            self.handle_completed_success()
            return
        else:
            # the broker may return no response at all.
            status_code = response.status_code if response is not None else None
            content = response.content.decode("utf-8", errors="replace") if response is not None else None
            self.handle_completed_failure(msg=f"Manifest apply failed with status code: {status_code}")
            logger.error("manifest: %s", loggable_manifest(self.data))
            logger.error("response: %s", content)
            msg = f"Manifest apply failed with status code: {status_code}\nmanifest: {loggable_manifest(self.data)}\nresponse: {content}"
            raise CommandError(msg)
