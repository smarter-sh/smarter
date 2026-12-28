"""
Begin a prompt: reset the harness for it, check its budgets, and announce it.

A harness runs one prompt at a time, and :meth:`BeginPromptMixin.begin_prompt` is the first thing that
:meth:`~smarter.apps.backoffice.harness.harness.SmarterHarness.harness` does. It records the prompt's session, who
prompts and who pays (the LLMClient's owner, or in the web console's workbench, the person who is prompting), and the
Smarter API key that authenticated it, clears what the last prompt left behind, and sends the ``prompt_started`` signal.

:meth:`BeginPromptMixin.authorize_budgets` checks, before the LLM is called, that no budget forbids charges to anything
the prompt is charged to: the Provider, the LLMClient, the person, their account and the API key. A used-up budget
raises :class:`~smarter.apps.core.account.models.SmarterBudgetExceededError`, which the harness answers with a message
of its own, without calling the LLM.
"""

from typing import Optional, Union

from smarter.apps.backoffice.harness.base.completions import (
    CompletionsMixin,
)
from smarter.apps.backoffice.harness.base.const import (
    should_log,
)
from smarter.apps.backoffice.harness.base.guardrails import (
    GuardrailsMixin,
)
from smarter.apps.backoffice.harness.base.request_response.completion import (
    RequestResponseMixin,
)
from smarter.apps.backoffice.harness.base.side_by_side import (
    SideBySideMixin,
)
from smarter.apps.backoffice.harness.signals import prompt_started
from smarter.apps.backoffice.llmtool.plugin.base import PluginBase
from smarter.apps.backoffice.prompt.budgets import (
    prompt_budget_resources,
)
from smarter.apps.backoffice.prompt.experiments import SessionSettings
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.core.account.models import UserProfile, charge_authorization
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)


class BeginPromptMixin(SideBySideMixin, RequestResponseMixin, CompletionsMixin, GuardrailsMixin):
    """
    The first step of a prompt: reset the harness's state for it, and check the budgets that it is charged to.

    It is the first of the harness's lifecycle mixins, and builds on every rule of a prompt: side by side answers,
    requests and responses, completions and guardrails, and through them the rest of the base class.
    """

    #: The prompt settings that answer the session: its LLMClient's, with the changes of its A/B test's variant, if
    #: it has one. See :mod:`smarter.apps.backoffice.prompt.experiments`.
    session_settings: Optional[SessionSettings] = None

    def authorize_budgets(self) -> None:
        """
        Check the budgets of everything that a prompt completion is charged to, before calling the LLM.

        The user is :attr:`billed_user_profile`: the LLMClient's owner, or in the web console's
        workbench, the person who is prompting.

        :raises SmarterBudgetExceededError: if a budget's resource lock forbids charges to the provider,
            the llmclient, the user, their account, or the Smarter API key that authenticated the prompt.
        """
        resources = prompt_budget_resources(
            provider=getattr(self, "provider", None),
            llmclient=getattr(self.prompt, "llmclient", None),
            billed_user_profile=self.billed_user_profile,
            smarter_api_key=self.smarter_api_key,
        )
        locators = [resource.record_locator for resource in resources]
        charge_authorization(locators, self.__class__.__name__)

    def begin_prompt(
        self,
        user_profile: UserProfile,
        prompt: Prompt,
        data: Union[SmarterDictType, list],
        plugins: Optional[list[PluginBase]],
        prompting_user_profile: Optional[UserProfile],
        smarter_api_key: Optional[SmarterAuthToken] = None,
    ) -> None:
        """
        Reset the harness's state for a new prompt, and send the ``prompt_started`` signal.

        :param user_profile: The LLMClient owner's profile. The session's own, ``prompt.user_profile``, replaces it.
        :param prompt: The chat session.
        :param data: The body of the request, which holds the person's message.
        :param plugins: The LLMClient's plugins, or None.
        :param prompting_user_profile: The profile of the person who prompts from the web console's workbench, who pays
            for the prompt, or None.
        :param smarter_api_key: The Smarter API key that authenticated the prompt, which is charged too, or None.
        :raises SmarterValueError: If ``prompt`` is not a :class:`~smarter.apps.backoffice.prompt.models.Prompt`.
        """
        plugins_list = [plugin.name for plugin in plugins] if plugins else []
        logger.debug(
            "called with user_profile=%s, prompt=%s, plugins=%s",
            user_profile,
            prompt,
            plugins_list,
        )
        self._prompt = prompt
        self.user_profile = user_profile
        if prompt and prompt.user_profile:
            self._user_profile = prompt.user_profile
            self._account = prompt.user_profile.account
            self._user = prompt.user_profile.user
            logger.debug(
                "reinitialized user_profile from prompt: %s, user_profile: %s",
                prompt,
                self._user_profile,
            )
        # the owner pays, except for a prompt from the workbench, whose user pays.
        self.prompting_user_profile = prompting_user_profile
        # the key that authenticated the prompt, if any, is charged too.
        self.smarter_api_key = smarter_api_key
        self.data = data  # type: ignore[assignment]
        self.plugins = plugins
        self.prompt_cache_key = None
        self.prompt_cacheable = False
        self.confirmation = None
        self.content_choice = None
        self.answered_choice = None
        self.session_settings = None
        self.side_by_side = None

        prompt_started.send(sender=self.harness, prompt=self.prompt, data=self.data)
        self.iteration = 1

        if not isinstance(self.prompt, Prompt):
            raise SmarterValueError(
                f"{self.formatted_class_name}: prompt must be an instance of Prompt, got {type(self.prompt)}"
            )


__all__ = ["BeginPromptMixin"]
