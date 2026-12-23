"""Verify that the Stackademy LLMClients work, with a real prompt to each one."""

from django.core.management import CommandError

from smarter.apps.backoffice.prompt.contract.models import PromptChatApiMessage
from smarter.apps.core.account.caching import get_cached_admin_user_for_account
from smarter.apps.core.account.models import Account, UserProfile
from smarter.apps.frontoffice.llmclient.models import LLMClient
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
"""The Stackademy LLMClients, in :data:`~smarter.apps.frontoffice.llmclient.const.STACKADEMY_REPOSITORY_URL`."""

VERIFICATION_PROMPT = "Do you offer any courses on AI?"
"""The prompt that each Stackademy LLMClient must answer with its plugin's course catalogue data."""


class Command(SmarterCommand):
    """
    Django manage.py verify_stackademy command.

    Verifies that the Stackademy LLMClients of an account work: it sends each one a real, billable
    prompt, through the chat api, and fails unless the LLM called the LLMClient's plugin, the
    plugin returned course catalogue data, and the LLM answered. It creates nothing.

    The Stackademy resources are the manifests of the Stackademy project,
    https://github.com/smarter-sh/stackademy, which ``manage.py load_from_github`` applies:
    ``manage.py initialize_platform`` loads it for the Smarter admin, then runs this command.
    The platform provides what they query: the Stackademy test database, and the course catalogue.

    - ``stackademy_sql``: its SqlPlugin queries the Stackademy test database, with a SqlConnection.
    - ``stackademy_api``: its ApiPlugin queries this platform's Stackademy course catalogue,
      ``/api/v1/demos/stackademy/course-catalogue/``, with an ApiConnection.
    """

    help = (
        "Verify that the Stackademy LLMClients work, with a real, billable prompt to each one. "
        "Load https://github.com/smarter-sh/stackademy with load_from_github first."
    )

    def add_arguments(self, parser):
        """Add arguments to the command."""

        parser.add_argument(
            "--account_number",
            type=str,
            help="The account whose admin owns the Stackademy LLMClients. Defaults to the Smarter account.",
            default=SMARTER_ACCOUNT_NUMBER,
        )

    def handle(self, *args, **options):
        """Verify the Stackademy LLMClients."""
        self.handle_begin()

        account_number = options.get("account_number")
        if not account_number:
            logger.error("account number is required.")
            self.handle_completed_failure(msg="account number is required.")
            return
        try:
            account = Account.get_cached_object(invalidate=False, account_number=account_number)
        except Account.DoesNotExist:
            account = None
        if not account:
            logger.error(
                "Account with account number %s does not exist.",
                account_number,
            )
            self.handle_completed_failure(msg=f"Account with account number {account_number} does not exist.")
            return
        admin_user = get_cached_admin_user_for_account(account=account)
        if not admin_user:
            logger.error("No admin user found for account %s.", account_number)
            self.handle_completed_failure(msg=f"No admin user found for account {account_number}.")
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
        Verify that each of the Stackademy LLMClients works, with a single-use api key.

        :param user_profile: The owner of the Stackademy LLMClients.
        :raises CommandError: If an LLMClient doesn't work.
        """
        # the single-use api key is deleted, whether or not the verification succeeded.
        with single_use_api_key(user_profile, "verify_stackademy") as token_key:
            for name in STACKADEMY_LLMCLIENTS:
                self.verify_llmclient(name=name, user_profile=user_profile, token_key=token_key)

    def verify_llmclient(self, name: str, user_profile: UserProfile, token_key: str) -> None:
        """
        Verify that a Stackademy LLMClient answers :data:`VERIFICATION_PROMPT` with its plugin's data.

        The prompt is sent in-process to the chat api, with
        :func:`~smarter.apps.frontoffice.llmclient.prompting.chat_api.prompt_llmclient`. The LLMClient works if the
        prompt succeeds, the LLM calls a tool, every tool call returns data, and the LLM answers.

        :param name: The LLMClient's name.
        :param user_profile: The owner of the LLMClient.
        :param token_key: An api key of the owner.
        :raises CommandError: If the LLMClient doesn't work.
        """
        logger.debug("verifying LLMClient %s", name)
        try:
            llmclient = LLMClient.objects.get(name=name, user_profile=user_profile)
        except LLMClient.DoesNotExist as e:
            raise CommandError(f"LLMClient {name} does not exist.") from e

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
        True if a tool message holds no data, e.g. ``""`` or ``[]``, which a failed plugin returns.

        :param message: A message whose role is ``tool``.
        :returns: Whether the tool returned nothing.
        :rtype: bool
        """
        content = message.content
        if not isinstance(content, str):
            return not content
        try:
            return not json.loads(content)
        except json.JSONDecodeError:
            return not content.strip()
