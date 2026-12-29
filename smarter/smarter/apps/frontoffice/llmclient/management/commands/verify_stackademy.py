"""
The ``verify_stackademy`` command, which tests the Stackademy LLMClients with a real prompt to each one.

``manage.py initialize_platform`` runs it after it has loaded the Stackademy project, so that a deployment shows at once
whether prompts, plugins and Connections work together on the new platform.
"""

from django.core.management import CommandError

from smarter.apps.backoffice.prompt.contract.models import PromptChatApiMessage
from smarter.apps.core.account.caching import get_cached_admin_user_for_account
from smarter.apps.core.account.models import Account, UserProfile
from smarter.apps.frontoffice.llmclient.models import LLMClient, LLMClientAPIKey
from smarter.apps.frontoffice.llmclient.prompting import (
    SmarterLLMClientPromptError,
    prompt_llmclient,
    single_use_api_key,
)
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.lib import json, logging
from smarter.lib.django.management.base import SmarterCommand
from smarter.lib.openai.enum import OpenAIMessageKeys

logger = logging.getSmarterLogger(__name__)

STACKADEMY_LLMCLIENTS = ("stackademy_sql", "stackademy_api")
"""The names of the LLMClients to verify, whose manifests are in the Stackademy repository."""

VERIFICATION_PROMPT = "Do you offer any courses on AI?"
"""The prompt that is sent to each LLMClient.

The answer requires the course catalogue data of its plugin.
"""


class Command(SmarterCommand):
    """
    Verify that the Stackademy LLMClients of an account answer a prompt with the data of their plugins.

    The command sends each LLMClient a real, billable prompt through the chat api. It fails unless the LLM called the
    LLMClient's plugin, the plugin returned data, and the LLM answered. The only thing that it creates is an API key,
    which it deletes at the end.

    - ``stackademy_sql`` has a SqlPlugin, which queries the Stackademy database through a SqlConnection.
    - ``stackademy_api`` has an ApiPlugin, which queries the platform's own course catalogue,
      ``/api/v1/demos/stackademy/course-catalogue/``, through an ApiConnection.

    The manifests of these resources are in https://github.com/smarter-sh/stackademy. Apply them first, with
    ``manage.py load_from_github``. The platform provides the database and the course catalogue.
    """

    help = (
        "Verify that the Stackademy LLMClients work, with a real, billable prompt to each one. "
        "Load https://github.com/smarter-sh/stackademy with load_from_github first."
    )

    def add_arguments(self, parser):
        """
        Add the ``--account_number`` option, which defaults to the Smarter account.

        :param parser: The command's argument parser.
        """

        parser.add_argument(
            "--account_number",
            type=str,
            help="The account whose admin owns the Stackademy LLMClients. Defaults to the Smarter account.",
            default=SMARTER_ACCOUNT_NUMBER,
        )

    def handle(self, *args, **options):
        """
        Verify the LLMClients that belong to the account's admin user.

        No prompt is sent if the account does not exist or has no admin user.

        :param args: Positional arguments, which are ignored.
        :param options: The parsed options, of which ``account_number`` is used.
        :raises SystemExit: With status 1, if there is no such account, it has no admin user, or an LLMClient does not
            work.
        """
        self.handle_begin()

        account_number = options.get("account_number")
        if not account_number:
            self.handle_completed_failure(CommandError("account number is required."))
            return
        try:
            account = Account.get_cached_object(invalidate=False, account_number=account_number)
        except Account.DoesNotExist:
            account = None
        if not account:
            error = CommandError(f"Account with account number {account_number} does not exist.")
            self.handle_completed_failure(error)
            return
        admin_user = get_cached_admin_user_for_account(account=account)
        if not admin_user:
            error = CommandError(f"No admin user found for account {account_number}.")
            self.handle_completed_failure(error)
            return

        try:
            user_profile = UserProfile.get_cached_object(account=account, user=admin_user)
            self.verify_llmclients(user_profile=user_profile)
        # pylint: disable=W0718
        except Exception as e:
            self.handle_completed_failure(e)
            return

        self.handle_completed_success()

    def verify_llmclients(self, user_profile: UserProfile) -> None:
        """
        Verify each of the Stackademy LLMClients, with one API key that is deleted afterwards.

        :param user_profile: The owner of the LLMClients.
        :raises CommandError: If an LLMClient does not work.
        """
        # the single-use api key is deleted, whether or not the verification succeeded.
        with single_use_api_key(user_profile, "verify_stackademy") as token_key:
            for name in STACKADEMY_LLMCLIENTS:
                self.verify_llmclient(name=name, user_profile=user_profile, token_key=token_key)

    def verify_llmclient(self, name: str, user_profile: UserProfile, token_key: str) -> None:
        """
        Verify that an LLMClient answers :data:`VERIFICATION_PROMPT` with the data of its plugin.

        The prompt is sent to the chat api in-process, with
        :func:`~smarter.apps.frontoffice.llmclient.prompting.chat_api.prompt_llmclient`. The LLMClient works if the LLM
        calls at least one tool, every tool call returns data, and the LLM answers.

        An LLMClient that has an API key of its own refuses the command's. It is skipped, with a warning.

        :param name: The LLMClient's name.
        :param user_profile: The owner of the LLMClient.
        :param token_key: An API key of the owner.
        :raises CommandError: If the LLMClient does not exist or does not work.
        """
        logger.debug("verifying LLMClient %s", name)
        try:
            llmclient = LLMClient.objects.get(name=name, user_profile=user_profile)
        except LLMClient.DoesNotExist as e:
            raise CommandError(f"LLMClient {name} does not exist.") from e

        if LLMClientAPIKey.has_active_api_key(llmclient, invalidate=True):
            warning = f"LLMClient {name} was not verified: it accepts only the API key that is attached to it."
            logger.warning("%s", warning)
            self.stdout.write(self.style.WARNING(warning))
            return

        try:
            result = prompt_llmclient(llmclient, token_key, VERIFICATION_PROMPT)
        except SmarterLLMClientPromptError as e:
            raise CommandError(str(e)) from e

        tool_messages = [message for message in result.messages if message.role == OpenAIMessageKeys.TOOL_MESSAGE_KEY]
        if not tool_messages:
            raise CommandError(f"LLMClient {name} did not call its plugin to answer '{VERIFICATION_PROMPT}'.")
        empty = [message.name for message in tool_messages if self.is_empty_tool_result(message)]
        if empty:
            raise CommandError(f"LLMClient {name}'s tool calls {', '.join(map(str, empty))} returned no data.")
        answers = [
            message
            for message in result.messages
            if message.role == OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY and message.content
        ]
        if not answers:
            raise CommandError(f"LLMClient {name} did not answer '{VERIFICATION_PROMPT}'.")

        logger.debug("LLMClient %s works.", name)
        self.stdout.write(self.style.SUCCESS(f"LLMClient {name} works: its plugin returned course catalogue data."))

    @staticmethod
    def is_empty_tool_result(message: PromptChatApiMessage) -> bool:
        """
        Return whether a tool message contains no data, e.g. ``""`` or ``[]``, which a plugin that failed returns.

        :param message: A message whose role is ``tool``.
        :returns: True if the message contains no data.
        """
        content = message.content
        if not isinstance(content, str):
            return not content
        try:
            return not json.loads(content)
        except json.JSONDecodeError:
            return not content.strip()
