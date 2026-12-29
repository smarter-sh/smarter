"""
The ``seed_chat_history`` command, which seeds the prompt history by sending real prompts.

It is for local development and testing. The prompts go to an LLM provider, so they are billed.
"""

import glob
import os
import secrets
from pathlib import Path

from smarter.apps.backoffice.harness.providers import (
    smarter_compatible_client,
)
from smarter.apps.backoffice.prompt.const import SMARTER_EXAMPLE_LLM_CLIENT_NAME
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.core.account.caching import get_cached_admin_user_for_account
from smarter.apps.core.account.models import Account, UserProfile
from smarter.apps.frontoffice.llmclient.models import LLMClient, LLMClientPlugin
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.lib import json
from smarter.lib.django.management.base import SmarterCommand

HERE = Path(__file__).resolve().parent
"""The path of the folder of the commands, whose ``data`` folder has the prompts."""

default_handler = smarter_compatible_client.default_handler
"""The function that sends a prompt to an LLM provider, and records its history."""


# pylint: disable=E1101
class Command(SmarterCommand):
    """
    Send the prompts in ``data/*.json`` to the ``example`` LLMClient, in one new chat session.

    Each prompt runs with the LLMClient's plugins, and its history is recorded as any other prompt's. The command
    therefore also checks that prompts, plugins and tool calls work together. It needs the Smarter account, its
    administrator, and the ``example`` LLMClient, with at least one plugin.
    """

    def handle(self, *args, **options):
        """
        Send the prompts.

        :param args: Unused.
        :param options: The command's options, unused.
        :raises Account.DoesNotExist: If the Smarter account does not exist.
        :raises LLMClient.DoesNotExist: If its administrator has no ``example`` LLMClient.
        :raises ValueError: If the account has no administrator, or the LLMClient has no plugin.
        """
        self.handle_begin()

        data_folder_path = os.path.join(HERE, "data", "*.json")

        account = Account.objects.get(account_number=SMARTER_ACCOUNT_NUMBER)
        if not account:
            self.handle_completed_failure(msg=f"Account not found: {SMARTER_ACCOUNT_NUMBER}")
            raise ValueError(f"Account not found: {SMARTER_ACCOUNT_NUMBER}")

        user = get_cached_admin_user_for_account(account=account)
        if not user:
            self.handle_completed_failure(msg=f"User not found for account: {account}")
            raise ValueError(f"User not found for account: {account}")

        user_profile = UserProfile.get_cached_object(account=account, user=user)
        if not user_profile:
            self.handle_completed_failure(msg=f"User profile not found for account: {account} user: {user}")
            raise ValueError(f"User profile not found for account: {account} user: {user}")

        llmclient = LLMClient.objects.get(user_profile=user_profile, name=SMARTER_EXAMPLE_LLM_CLIENT_NAME)
        if not llmclient:
            self.handle_completed_failure(msg=f"LLMClient not found {SMARTER_EXAMPLE_LLM_CLIENT_NAME}")
            raise ValueError(f"LLMClient not found {SMARTER_EXAMPLE_LLM_CLIENT_NAME}")

        session_key = "seed_chat_history.py_" + secrets.token_urlsafe(16)
        prompt, _ = Prompt.objects.get_or_create(
            session_key=session_key,
            llmclient=llmclient,
            user_profile=user_profile,
            url="https://localhost:9357/seed-prompt-history",
            ip_address="192.1.1.1",
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/58.0.3029.110 Safari/537.3",
        )

        for file_path in glob.glob(data_folder_path):
            self.stdout.write(self.style.NOTICE(f"Processing file: {file_path}"))
            with open(file_path, encoding="utf-8") as file:
                data = json.loads(file.read())
                plugins = LLMClientPlugin().plugins(llmclient=llmclient)
                if not plugins or len(plugins) == 0:
                    raise ValueError(
                        f"No plugins found for llmclient: {llmclient}. "
                        "Seeding the prompt history is only useful if the LLMClient has "
                        "one or more plugins. Please check the LLMClientPlugin model."
                    )

                default_handler(prompt=prompt, plugins=plugins, user=user_profile.cached_user, data=data)  # type: ignore
                self.stdout.write(self.style.SUCCESS("Prompt history seeded."))
        self.handle_completed_success()
