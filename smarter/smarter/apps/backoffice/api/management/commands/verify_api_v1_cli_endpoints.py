# pylint: disable=W0613
"""
``manage.py verify_api_v1_cli_endpoints``: apply an example manifest through the cli api, and print the response.

It is a manual check that the api answers, and an example of how a program calls it with an API key.
"""

import os
from typing import Optional

import yaml
from django.test import Client

from smarter.apps.backoffice.api.v1.cli.urls import ApiV1CliReverseViews
from smarter.apps.core.account.caching import get_cached_admin_user_for_account
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.common.conf import smarter_settings
from smarter.common.const import SMARTER_ACCOUNT_NUMBER, SmarterEnvironments
from smarter.lib import json
from smarter.lib.django.management.base import SmarterCommand
from smarter.lib.django.shortcuts import reverse
from smarter.lib.typing import SmarterDictType

HERE = os.path.abspath(os.path.dirname(__file__))
"""The folder of this module, which holds ``data/plugin.yaml``."""


class Command(SmarterCommand):
    """
    Apply ``data/plugin.yaml`` through ``/api/v1/cli/apply``, as a user of an account.

    .. code-block:: console

        python manage.py verify_api_v1_cli_endpoints
        python manage.py verify_api_v1_cli_endpoints 2718-2818-0001 hr_admin

    The command creates an API key for the user, sends the manifest with Django's test client, in this process, prints
    the url and the response, and deletes the key, whether or not the request succeeded. The key is printed too. The
    plugin that the manifest declares is not deleted.
    """

    help = "Run API CLI endpoint verifications."
    _data: Optional[SmarterDictType] = None

    @property
    def data(self) -> Optional[SmarterDictType]:
        """
        Return the example manifest, from ``data/plugin.yaml``.

        The file is read once.

        :returns: The manifest, as a dictionary.
        """
        if self._data is None:
            file_path = os.path.join(HERE, "data", "plugin.yaml")
            with open(file_path, encoding="utf-8") as file:
                data = file.read()
                self._data = yaml.safe_load(data)
        return self._data

    def add_arguments(self, parser):
        """
        Add the account number and the username, which are optional.

        :param parser: The command's argument parser.
        """
        parser.add_argument(
            "account_number", type=str, nargs="?", default=f"{SMARTER_ACCOUNT_NUMBER}", help="a Smarter account number."
        )
        parser.add_argument(
            "username",
            type=str,
            nargs="?",
            default=smarter_settings.platform_admin_username,
            help="A user associated with the Smarter account.",
        )

    def handle(self, *args, **options):
        """
        Create the API key, send the request, and delete the key.

        An account or user that doesn't exist, or a user who isn't staff, and so can't have an API key, is reported as a
        failure.

        :param args: Unused.
        :param options: The parsed options: ``account_number`` and ``username``.
        """
        self.handle_begin()

        username = options["username"]
        account_number = options["account_number"]

        account = Account.get_by_account_number(account_number)
        if not account:
            self.handle_completed_failure(msg=f"Account with account number '{account_number}' does not exist.")
            return
        # the account's admin, unless another user of the account is named.
        user = get_cached_admin_user_for_account(account=account)
        try:
            if username and username != user.get_username():
                user = User.objects.get(username=username)
            user_profile = UserProfile.get_cached_object(account=account, user=user)
        except (User.DoesNotExist, UserProfile.DoesNotExist):
            user_profile = None
        if not user_profile:
            self.handle_completed_failure(
                msg=f"No user profile for user '{username}' associated with account {account.account_number}."
            )
            return
        user = user_profile.cached_user
        if not user.is_staff:
            # an api key can only be created for a staff user.
            self.handle_completed_failure(msg=f"User '{user.username}' is not a staff user, and can't have an api key.")
            return

        # generate an auth token (api key) for this job.
        token_record, token_key = SmarterAuthToken.objects.create(  # type: ignore[call-arg]
            user_profile=user_profile,
            name="verify_api:v1:cli:endpoints",
            user=user,
            description="DELETE ME: single-use key created by manage.py verify_api:v1:cli:endpoints",
        )

        self.stdout.write(self.style.NOTICE("Running API CLI endpoint verifications."))
        self.stdout.write("*" * 80)
        self.stdout.write("Environment: " + self.style.SUCCESS(f"{smarter_settings.environment}"))
        self.stdout.write("Account: " + self.style.SUCCESS(f"{account_number}"))
        self.stdout.write("User: " + self.style.SUCCESS(f"{user.username}"))
        self.stdout.write("single-use API key: " + self.style.SUCCESS(f"{token_key}"))
        self.stdout.write("*" * 80)

        def get_response(path, manifest: Optional[str] = None):
            """
            Send a POST request to a path of the api, and print its url and its response.

            In a cloud environment, the request is given the platform's domain as its host, because Django refuses an
            unknown one.

            :param path: The path, e.g. ``/api/v1/cli/apply``.
            :param manifest: The request's body, or None.
            """
            client = Client()
            client.force_login(user=user)  # type: ignore

            headers = {"Authorization": f"Token {token_key}"}
            http_host = smarter_settings.environment_platform_domain

            if smarter_settings.environment in SmarterEnvironments.aws_environments:
                response = client.post(
                    path=path, data=manifest, content_type="application/json", HTTP_HOST=http_host, headers=headers
                )
                url = f"https://{smarter_settings.environment_platform_domain}{path}"
            else:
                response = client.post(path=path, data=manifest, content_type="application/json", headers=headers)
                url = f"http://localhost:9357{path}"

            response_content = response.content.decode("utf-8")
            response_json = json.loads(response_content)

            self.stdout.write("url: " + self.style.NOTICE(url))
            response_text = json.dumps(response_json) + "\n"
            self.stdout.write("response: " + self.style.SUCCESS(response_text))

        path = reverse(ApiV1CliReverseViews.namespace + ApiV1CliReverseViews.apply, kwargs={})
        try:
            get_response(path, manifest=self.data)  # type: ignore
        finally:
            # the single-use api key is deleted, whether or not the verification succeeded.
            token_record.delete()

        # path = reverse("api:v1:cli:deploy_view", kwargs={"kind": "plugin", "name": "PluginVerification"})
        # get_response(path)

        # path = reverse("api:v1:cli:describe_view", kwargs={"kind": "plugin", "name": "PluginVerification"})
        # get_response(path)

        # path = reverse("api:v1:cli:logs_kind_name_view", kwargs={"kind": "plugin", "name": "PluginVerification"})
        # get_response(path)

        # path = reverse("api:v1:cli:get_view", kwargs={"kind": "plugins"})
        # get_response(path)

        # path = reverse("api:v1:cli:delete_view", kwargs={"kind": "plugin", "name": "PluginVerification"})
        # get_response(path)

        # path = reverse("api:v1:cli:manifest_view", kwargs={"kind": "plugin"})
        # get_response(path)

        # path = reverse("api:v1:cli:status_view")
        # get_response(path)

        # path = reverse("api:v1:cli:whoami_view")
        # get_response(path)

        self.handle_completed_success()
