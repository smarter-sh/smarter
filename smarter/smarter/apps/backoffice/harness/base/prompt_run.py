"""
The state of the prompt that a harness runs: its session, who prompts and pays, and its Provider.

:class:`PromptRunState` is the root of :class:`~smarter.apps.backoffice.harness.base.SmarterHarnessBase`. It holds what
a harness needs to know about the prompt that it is running, besides the request itself:

- the chat session (:class:`~smarter.apps.backoffice.prompt.models.Prompt`) and its saved thread;
- who prompts, who pays, and the Smarter API key that authenticated the prompt;
- the :class:`~smarter.apps.backoffice.provider.models.Provider` that answers it.

The user, account and user profile come from :class:`~smarter.apps.core.account.mixins.account.AccountMixin`. What a
prompt writes to the database, its tool calls, plugin usage and charges, is queued by the prompt and account apps' own
``queue_*`` functions, which the provider's other parts call.
"""

from collections.abc import Sequence
from typing import Optional

from smarter_types.messages import SmarterThreadMessage

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.thread import load_thread, save_changes
from smarter.apps.backoffice.provider.models import (
    Provider,
    get_cached_active_provider_for_user,
)
from smarter.apps.core.account.mixins import AccountMixin
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.common.const import SMARTER_CHAT_SESSION_KEY_NAME
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django import waffle


# pylint: disable=W0613
def should_log(level):
    """
    Return whether the harness's base modules log: while the ``PROMPT_LOGGING`` waffle switch is on.

    :param level: The level of the log entry, unused.
    :returns: True if the switch is on.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.PROMPT_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class PromptRunState(AccountMixin):
    """
    The prompt that a harness runs: its chat session, its saved thread, who prompts and pays, and its Provider.

    A harness is usually created before its prompt, and given the prompt when it runs. Setting :attr:`prompt`
    forgets the previous prompt's saved thread.
    """

    __slots__ = (
        "_prompt",
        "_loaded_thread",
        "_last_saved_thread",
        "_provider_name",
        "_provider",
        "_prompting_user_profile",
        "_smarter_api_key",
        "_ready",
    )

    def __init__(self, *args, **kwargs):
        """
        Initialize the prompt run's state.

        :param kwargs: Passed on to :class:`~smarter.apps.core.account.mixins.account.AccountMixin`. These keys are read
            here:

            - ``session_key`` (:data:`~smarter.common.const.SMARTER_CHAT_SESSION_KEY_NAME`): the chat
              session to run, found by its key.
            - ``prompt``: the chat session to run, when no session key is given.
            - ``provider_name`` and ``provider``: the Provider that answers the prompt, or its name.
            - ``prompting_user_profile``: see :attr:`prompting_user_profile`.
            - ``smarter_api_key``: see :attr:`smarter_api_key`.
        """
        self._prompt: Optional[Prompt] = None
        self._loaded_thread: Optional[list[SmarterThreadMessage]] = None
        self._last_saved_thread: list[SmarterThreadMessage] = []
        self._provider_name: Optional[str] = kwargs.get("provider_name", None)
        self._provider: Optional[Provider] = kwargs.get("provider", None)
        self._prompting_user_profile: Optional[UserProfile] = kwargs.get("prompting_user_profile", None)
        self._smarter_api_key: Optional[SmarterAuthToken] = kwargs.get("smarter_api_key", None)
        self._ready: bool = False
        super().__init__(*args, **kwargs)
        session_key = kwargs.get(SMARTER_CHAT_SESSION_KEY_NAME, None)
        if session_key:
            self._prompt = Prompt.get_cached_object(session_key=session_key)  # type: ignore
        else:
            # normal: a provider is created before its prompt, which it is given per request.
            self._prompt = kwargs.get("prompt", None)

    @property
    def ready(self) -> bool:
        """
        Return whether the harness can run its prompt: its user is known, and it has a prompt.

        :returns: True once both are set.
        """
        if self._ready:
            return True
        super_ready = bool(super().ready)
        if not super_ready:
            logger.warning("is not ready because the superclass is not ready.")
            return False
        self._ready = isinstance(self.prompt, Prompt)
        if not self._ready:
            logger.warning("is not ready because prompt is not set.")
        return self._ready

    @property
    def prompt(self) -> Optional[Prompt]:
        """
        Return the chat session that the harness runs.

        :returns: The session, or None before the provider is given one.
        """
        return self._prompt

    @prompt.setter
    def prompt(self, value: Optional[Prompt]) -> None:
        """
        Set the chat session that the harness runs, and forget the previous session's saved thread.

        :param value: The session, or None.
        :raises SmarterValueError: If the value is neither a Prompt nor None.
        """
        if not isinstance(value, Prompt) and value is not None:
            raise SmarterValueError("Prompt must be an instance of Prompt or None")
        self._prompt = value
        self._loaded_thread = None
        self._last_saved_thread = []

    @property
    def prompting_user_profile(self) -> Optional[UserProfile]:
        """
        Return the profile of the person who prompts from the web console's workbench.

        It is not :attr:`user_profile`, the LLMClient's owner, whose provider, plugins and secrets
        the prompt runs with. It is None for every other prompt, e.g. to a deployed LLMClient,
        from the cli or an SDK, or from an Orchestrator's run.

        :returns: The workbench user's profile, or None.
        """
        return self._prompting_user_profile

    @prompting_user_profile.setter
    def prompting_user_profile(self, value: Optional[UserProfile]) -> None:
        """
        Set the profile of the person who sent the prompt.

        :param value: The workbench user's profile, or None for any other prompt.
        :raises SmarterValueError: If the value is neither a UserProfile nor None.
        """
        if value is not None and not isinstance(value, UserProfile):
            raise SmarterValueError(f"prompting_user_profile must be a UserProfile or None, got {type(value)}")
        self._prompting_user_profile = value

    @property
    def smarter_api_key(self) -> Optional[SmarterAuthToken]:
        """
        Return the Smarter API key that authenticated the prompt, if one did.

        The key is charged for the prompt too, and the prompt must respect its budgets.

        :returns: The key, or None for a prompt that no key authenticated, e.g. from the workbench, or to a
            deployed LLMClient's own host.
        """
        return self._smarter_api_key

    @smarter_api_key.setter
    def smarter_api_key(self, value: Optional[SmarterAuthToken]) -> None:
        """
        Set the Smarter API key that authenticated the prompt.

        :param value: The key, or None.
        :raises SmarterValueError: If the value is neither a SmarterAuthToken nor None.
        """
        if value is not None and not isinstance(value, SmarterAuthToken):
            raise SmarterValueError(f"smarter_api_key must be a SmarterAuthToken or None, got {type(value)}")
        self._smarter_api_key = value

    @property
    def billed_user_profile(self) -> Optional[UserProfile]:
        """
        Return the profile that a prompt's completion is charged to, and whose budgets it must respect.

        The LLMClient's owner, :attr:`user_profile`, pays for its prompts once it is deployed,
        except in the web console's workbench, where the person who is prompting pays:
        :attr:`prompting_user_profile`.

        :returns: The profile to charge.
        """
        if self._prompting_user_profile is not None:
            return self._prompting_user_profile
        return self.user_profile

    @property
    def saved_thread(self) -> Optional[list[SmarterThreadMessage]]:
        """
        Return the session's thread as it was saved: from Redis, or else from its PromptMessage rows.

        See :func:`smarter.apps.backoffice.prompt.thread.load_thread`. It is loaded once per prompt, and is what
        :meth:`save_thread_changes` compares the thread with.

        :returns: The messages in order, or None for a new session, or without a prompt.
        """
        if isinstance(self._loaded_thread, list):
            return self._loaded_thread
        if self.prompt is None:
            return None
        thread = load_thread(self.prompt.pk)
        self._last_saved_thread = list(thread)
        if thread:
            self._loaded_thread = thread
        return self._loaded_thread

    def save_thread_changes(self, thread: Optional[Sequence[SmarterThreadMessage]]) -> None:
        """
        Save each message of the thread that is new, or has changed, since the thread was last saved.

        Each message goes to Redis at once, and smarter-worker inserts its row. See
        :func:`smarter.apps.backoffice.prompt.thread.save_changes`. Nothing is saved without a prompt.

        :param thread: The thread now.
        """
        if self.prompt is None or not isinstance(thread, list):
            return
        self._last_saved_thread = save_changes(self.prompt.pk, self._last_saved_thread, thread)

    @property
    def provider_name(self) -> Optional[str]:
        """
        Return the name of the Provider that answers the prompt.

        :returns: The name, or None if the Provider isn't known.
        """
        if self.provider:
            return self.provider.name
        return None

    @property
    def provider(self) -> Optional[Provider]:
        """
        Return the Provider that answers the prompt.

        It is the one that the harness was given, or else the active Provider of its name that the user may read.

        :returns: The Provider, or None if there is none.
        """
        if self._provider is None and self._provider_name is not None:
            self._provider = get_cached_active_provider_for_user(self._provider_name, self.user_profile.user.username)  # type: ignore[union-attr]
            if not self._provider:
                # the profile's id, not the username, which is personal data.
                user_profile_id = self.user_profile.pk if self.user_profile else None
                logger.warning(
                    "property could not find an active provider with name '%s' for user profile %s.",
                    self._provider_name,
                    user_profile_id,
                )
        return self._provider


__all__ = ["PromptRunState", "should_log"]
