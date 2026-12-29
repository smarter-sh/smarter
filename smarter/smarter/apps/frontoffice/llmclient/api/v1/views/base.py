# pylint: disable=W0611
"""
The base class of the prompt API's views, which send a prompt to an LLMClient and return its result.

:class:`LLMClientApiBaseViewSet` finds the LLMClient that a request is for, checks that the client may prompt it, opens
the chat session, and runs the prompt with the handler of the LLMClient's provider.
:class:`~smarter.apps.frontoffice.llmclient.api.v1.views.default.DefaultLLMClientApiView` is the view that the urls use:
it adds the error handling.

The configuration API, which a client calls first, is
:class:`~smarter.apps.backoffice.prompt.views.detailviews.PromptConfigView`.
"""

import traceback
from functools import cached_property
from http import HTTPStatus
from typing import TYPE_CHECKING, List, Optional
from urllib.parse import urlparse

from django.contrib.auth import SESSION_KEY
from django.contrib.auth.models import User
from django.http import HttpRequest, HttpResponse, HttpResponseNotAllowed

from smarter.apps.backoffice.llmtool.plugin.base import PluginBase
from smarter.apps.backoffice.prompt.contract.builders import (
    PromptChatApiBadRequestError,
    PromptChatApiError,
    PromptChatApiForbiddenError,
    PromptChatApiNotFoundError,
    PromptChatApiNotReadyError,
    chat_error_response,
    displays_content_choices,
    prompt_result_v2,
    requested_contract,
    without_diagnostics,
)
from smarter.apps.backoffice.prompt.contract.const import (
    API_KEY_REQUIRED_MESSAGE,
    CHAT_CONTRACT_V2,
)
from smarter.apps.backoffice.prompt.models import PromptHelper
from smarter.apps.backoffice.prompt.progress import (
    prompt_event_stream_response,
    wants_event_stream,
)
from smarter.apps.backoffice.visitor.visitors import link_visitor
from smarter.apps.core.account.models import get_resolved_user
from smarter.apps.core.account.models.user_profile import UserProfile
from smarter.apps.core.account.views.base import SmarterOptionallyAuthenticatedApiView
from smarter.apps.core.journal.context import journal_context
from smarter.apps.core.journal.enum import (
    SmarterJournalApiResponseKeys,
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.apps.core.journal.http import (
    SmarterJournaledJsonErrorResponse,
    SmarterJournaledJsonResponse,
)
from smarter.apps.core.platform.api.token_authentication import authenticated_api_key
from smarter.apps.frontoffice.llmclient.end_users import (
    EndUser,
    authenticate_end_user,
)
from smarter.apps.frontoffice.llmclient.exceptions import SmarterLLMClientException
from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,
    LLMClientAPIKey,
    LLMClientHelper,
    LLMClientPlugin,
)
from smarter.apps.frontoffice.llmclient.prompting import prompt_context
from smarter.apps.frontoffice.llmclient.signals import llmclient_called
from smarter.common.conf import smarter_settings
from smarter.common.const import SmarterHttpMethods
from smarter.common.utils import is_authenticated_request, mask_url_query
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

if TYPE_CHECKING:
    from smarter.apps.backoffice.harness.protocols import (
        SmarterChatCompletionResponseType,
    )

base_logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])
logger = base_logger


# pylint: disable=too-many-instance-attributes
class LLMClientApiBaseViewSet(SmarterOptionallyAuthenticatedApiView):
    """
    The base class of the prompt API: a ``POST`` sends messages to an LLMClient, and returns the LLM's answer.

    The same view serves an LLMClient at each of its urls:

    - its default host, once it is deployed, e.g. ``https://customer-support.3141-5926-5359.api.example.com/prompt/``;
    - its verified custom domain, e.g. ``https://support.example.com/prompt/``;
    - the platform's own API, by hashed id or by id, e.g. ``https://platform.example.com/api/v1/llm-clients/1/prompt/``,
      which the web console's workbench calls;
    - the ``smarter prompt`` command, whose view (:mod:`smarter.apps.backoffice.api.v1.cli.views.nonbrokered.prompt`)
      calls this one in the same process.

    **How a prompt is handled**

    1. :meth:`dispatch` applies the rate limit, before any other work.
    2. It finds the LLMClient (:attr:`llmclient_helper`), and answers ``404`` if there is none.
    3. :meth:`authorize` checks that the client may prompt it, and identifies the application's signed-in user, if any.
    4. For a ``POST``, :attr:`chat_helper` opens the chat session, and the ``llmclient_called`` signal records the
       request.
    5. The superclass calls :meth:`post`, which runs the prompt.

    **Who the prompt runs as**

    A prompt runs as the LLMClient's owner, with the owner's provider, plugins and secrets, whoever sends it. It is also
    charged to the owner, except in the workbench: see :meth:`get_workbench_user_profile`.

    It is a Django view, not a Django REST Framework view. From
    :class:`~smarter.apps.core.account.views.base.SmarterOptionallyAuthenticatedApiView` it inherits the CSRF exemption,
    the rate limit, and the request's user, account and session key.
    """

    _llmclient_id: Optional[int] = None
    """The LLMClient's primary key, from the url or from :attr:`llmclient_helper`."""

    _llmclient_helper: Optional[LLMClientHelper] = None
    """The cached value of :attr:`llmclient_helper`."""

    _chat_helper: Optional[PromptHelper] = None
    """The cached value of :attr:`chat_helper`."""

    _name: Optional[str] = None
    """The LLMClient's name, from the url or from :attr:`llmclient_helper`."""

    http_method_names: list[str] = ["get", "post", "options"]
    """The methods that Django dispatches.

    :meth:`get` answers ``405``.
    """

    plugins: Optional[List[PluginBase]] = None
    """The LLMClient's plugins, which :meth:`dispatch` loads, and whose tools :meth:`post` offers to the LLM."""

    end_user: Optional[EndUser] = None
    """
    The signed-in user of the application that embeds the chat, or None for an anonymous session.

    :meth:`authorize` sets it.
    """
    include_diagnostics: bool = False
    """
    Whether responses contain the complete requests to and responses from the LLM, and the stack traces of errors.

    The view of the cli's ``prompt`` command sets it, with ``as_view(include_diagnostics=True)``. They are never sent to
    a browser. See :func:`smarter.apps.backoffice.prompt.contract.builders.without_diagnostics`.
    """

    forced_contract: Optional[int] = None
    """
    The version of the chat contract to return, whichever one the request asks for, or None to let the request choose.

    The view of the cli's ``prompt`` command sets it, with ``as_view(forced_contract=CHAT_CONTRACT_V1)``, because the
    cli's clients parse version 1.
    """

    def error_response(self, request, error: PromptChatApiError) -> SmarterJournaledJsonErrorResponse:
        """
        Return the prompt API's error response, which has the same shape for every error.

        See :func:`~smarter.apps.backoffice.prompt.contract.builders.chat_error_response`.

        :param request: The request.
        :param error: The error, which determines the response's status and message.
        :returns: The error response, without a stack trace.
        """
        return chat_error_response(
            request,
            error,
            thing=SmarterJournalThings(SmarterJournalThings.LLM_CLIENT),
            command=SmarterJournalCliCommands(SmarterJournalCliCommands.PROMPT),
        )

    @property
    def llmclient_id(self):
        """
        Return the primary key of the LLMClient.

        :returns: The id, or None if the url contains none and :attr:`llmclient_helper` hasn't found the LLMClient yet.
        """
        return self._llmclient_id

    @property
    def chat_helper(self) -> Optional[PromptHelper]:
        """
        Return the helper that holds the prompt's chat session, which the first access opens.

        If the request's session key belongs to a session of another LLMClient, the helper starts a new session, and the
        view adopts its key. The session is also linked to the visitor who sent the request.

        The helpers are compared with ``is not None``, never by truthiness: PromptHelper and LLMClientHelper are
        SmarterRequestMixins, whose ``__bool__`` is their readiness, and a helper for an anonymous request on a deployed
        LLMClient's host is never ready.

        :returns: The helper.
        :raises SmarterLLMClientException: If there is neither a session key nor an LLMClient.
        """
        if self._chat_helper is not None:
            return self._chat_helper

        if self.session_key or self.llmclient:
            self._chat_helper = PromptHelper(
                request=self.smarter_request,
                session_key=self.session_key,
                llmclient=self.llmclient,
                end_user=self.end_user.key if self.end_user else "",
            )
            # PromptHelper starts a new session when the key belongs to another llmclient's session.
            self._session_key = self._chat_helper.session_key
            if self._chat_helper.prompt is not None:
                link_visitor(self.request, self._chat_helper.prompt)
        else:
            raise SmarterLLMClientException(
                f"PromptHelper not found. name={self.name}, llmclient_id={self.llmclient_id}"
            )

        return self._chat_helper

    @property
    def llmclient_helper(self) -> Optional[LLMClientHelper]:
        """
        Return the helper that finds the LLMClient by the request's url, id or name, which the first access creates.

        The view then adopts the helper's id, url, user, account and user profile.

        :returns: The helper, or None if the request has no url, no id, and no user profile with a name.
        :raises LLMClient.DoesNotExist: If no LLMClient has the id.
        """
        if self._llmclient_helper is not None:
            return self._llmclient_helper
        # ensure that we have some combination of properties that can identify an llmclient
        if not (self.url or self.llmclient_id or (self.user_profile and self.name)):
            return None
        try:
            self._llmclient_helper = LLMClientHelper(
                request=self.smarter_request,
                name=self.name,
                llmclient_id=self.llmclient_id,
                # SmarterRequestMixin should have set these properties
                session_key=self.session_key,
                # and these, for AccountMixin,
                account=self.account,
                user=self.user,
                user_profile=self.user_profile,
            )
        # smarter.apps.frontoffice.llmclient.models.LLMClient.DoesNotExist: LLMClient matching query does not exist.
        except LLMClient.DoesNotExist as e:
            raise LLMClient.DoesNotExist(
                f"LLMClient not found. name={self.name}, llmclient_id={self.llmclient_id}"
            ) from e

        self._llmclient_id = self._llmclient_helper.llmclient_id
        self._url = urlparse(self._llmclient_helper.url)  # type: ignore
        self._user = self._llmclient_helper.user
        self._account = self._llmclient_helper.account
        self._user_profile = self._llmclient_helper.user_profile
        return self._llmclient_helper

    @property
    def name(self):
        """
        Return the name of the LLMClient.

        :returns: The name from the url, or else that of the LLMClient, or None if :attr:`llmclient_helper` hasn't been
            created.
        """
        if self._name:
            return self._name
        self._name = self._llmclient_helper.name if self._llmclient_helper is not None else None
        return self._name

    @property
    def llmclient(self):
        """
        Return the LLMClient that the request is for.

        :returns: The LLMClient, or None if :attr:`llmclient_helper` found none.
        """
        return self.llmclient_helper.llmclient if self.llmclient_helper is not None else None

    @cached_property
    def formatted_class_name(self) -> str:
        """
        Return the dotted name of this class and the instance's id, formatted for log messages.

        It depends only on the instance's identity, so it is computed once.

        :returns: The formatted name.
        """
        class_name = f"{__name__}.{LLMClientApiBaseViewSet.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    @property
    def is_web_platform(self):
        """
        Return whether the request was sent to the platform's own host, rather than to an LLMClient's.

        :returns: True if the request's host is ``smarter_settings.environment_platform_domain``.
        """
        host = self.smarter_request.get_host() if self.smarter_request else ""
        return host == smarter_settings.environment_platform_domain

    def is_workbench_request(self, request: HttpRequest, prompting_user) -> bool:
        """
        Return whether the prompt comes from the web console's workbench.

        The workbench sends its prompts to the platform's own host, as the user who is signed in to the web console, so
        the session's user is the request's user. A deployed LLMClient is prompted at its own host or custom domain. The
        cli and the SDKs authenticate with an API key, which never signs a user in to a session.

        :param request: The prompt's request.
        :param prompting_user: The request's user, resolved by ``get_resolved_user()``.
        :returns: True for a prompt from the workbench.
        """
        if not self.is_web_platform:
            return False
        if not isinstance(prompting_user, User):
            return False
        if not prompting_user.is_authenticated:
            return False
        session = getattr(request, "session", None)
        if session is None:
            return False
        session_user_id = session.get(SESSION_KEY)
        if session_user_id is None:
            return False
        return str(session_user_id) == str(prompting_user.pk)

    def get_workbench_user_profile(self, request: HttpRequest, prompting_user) -> Optional[UserProfile]:
        """
        Return the profile that is charged for a prompt from the workbench: that of the person who prompts.

        A prompt is charged to the LLMClient's owner, except in the workbench, where the person who develops or tries
        out the LLMClient pays for their own prompts. In both cases, the prompt runs with the owner's provider, plugins
        and secrets. The profile is the one that the person chose in the web console's user menu, or else their newest.

        :param request: The prompt's request.
        :param prompting_user: The request's user, resolved by ``get_resolved_user()``.
        :returns: The workbench user's profile, or None if the prompt doesn't come from the workbench or the user has no
            profile, in which case the prompt is charged to the LLMClient's owner.
        """
        if not self.is_workbench_request(request, prompting_user):
            return None
        try:
            user_profile = UserProfile.get_cached_object(user=prompting_user)
        except UserProfile.DoesNotExist:
            logger.warning(
                "user %s has no profile, so the prompt is charged to the LLMClient's owner. llmclient_id=%s",
                prompting_user.pk,
                self.llmclient_id,
            )
            return None
        return user_profile

    def authorize(
        self, request: HttpRequest, llmclient: LLMClient, llmclient_helper: LLMClientHelper, is_platform_url: bool
    ) -> None:
        """
        Check that the client may prompt the LLMClient, and set :attr:`end_user`, whose chat session it is.

        - An anonymous client may prompt only a deployed LLMClient, and only if it has no active API key.
        - An LLMClient that is hidden from the user is reported as not found, so that its existence isn't disclosed.
        - An LLMClient with an active API key accepts only that key, and its owner's own login. See
          :meth:`~smarter.apps.frontoffice.llmclient.models.LLMClientAPIKey.accepts_request`.
        - The LLMClient's authentication mode determines whether the application that embeds the chat must identify its
          user. See :func:`~smarter.apps.frontoffice.llmclient.end_users.authenticate_end_user`.

        Call it before the first access to :attr:`chat_helper`, which opens the session.

        :param request: The prompt's request.
        :param llmclient: The LLMClient.
        :param llmclient_helper: Its helper.
        :param is_platform_url: Whether the request was sent to the platform's own API, rather than to a deployed
            LLMClient's host.
        :raises PromptChatApiError: If the client may not prompt it. The exception describes the error response to
            return.
        """
        is_authenticated = is_authenticated_request(request)
        if not is_authenticated and not llmclient.deployed:
            # anonymous clients may prompt deployed LLMClients only. Their prompts run, and are
            # charged, as the LLMClient's owner. See dispatch()'s first lines.
            raise PromptChatApiNotFoundError("LLMClient not found.")
        if llmclient.is_hidden_from(get_resolved_user(request.user)):
            # a 404, as for an LLMClient that doesn't exist, so that a private or staff-only one can't be discovered.
            raise PromptChatApiNotFoundError("LLMClient not found.")
        if llmclient_helper.is_authentication_required and not is_authenticated:
            raise PromptChatApiForbiddenError("Forbidden. Please provide a valid API key.")
        if not LLMClientAPIKey.accepts_request(llmclient, request):
            raise PromptChatApiForbiddenError(API_KEY_REQUIRED_MESSAGE)
        is_platform_request = is_platform_url and is_authenticated
        self.end_user = authenticate_end_user(request, llmclient, is_platform_request=is_platform_request)

    def _find_llmclient(self, name: Optional[str]) -> bool:
        """
        Find the LLMClient of the request, and act as its owner.

        :param name: The LLMClient's name, if the url contains it. It is used only if the LLMClient isn't found by id or
            host.
        :returns: False if there is no such LLMClient.
        """
        try:
            llmclient = self.llmclient
        except LLMClient.DoesNotExist:
            # the client's error, e.g. a chat that is still configured for a deleted LLMClient.
            logger.info("LLMClient %s does not exist.", self.llmclient_id)
            return False
        if llmclient and llmclient.user_profile:
            if self._user_profile != llmclient.user_profile:
                self._user_profile = llmclient.user_profile
                self._account = llmclient.user_profile.account
                self._user = llmclient.user_profile.user
        else:
            self._name = self._name or name
        if self.llmclient:
            return True
        logger.warning(
            "Could not initialize LLMClientHelper url: %s, name: %s, user_profile_id: %s, id: %s",
            mask_url_query(self.url),
            self.name,
            self.user_profile.pk if self.user_profile else None,
            self.llmclient_id,
        )
        return False

    def _prepare_prompt(self, request: HttpRequest, *args, **kwargs) -> None:
        """
        Load the LLMClient's plugins, open the chat session, and send the ``llmclient_called`` signal.

        :param request: The request.
        :param args: The url's positional arguments, for the signal.
        :param kwargs: The url's keyword arguments, for the signal.
        """
        self.plugins = LLMClientPlugin().plugins(llmclient=self.llmclient)
        if self.llmclient_helper.is_llmclient and self.chat_helper is not None:  # type: ignore[union-attr]
            llmclient_called.send(
                sender=self.__class__,
                llmclient=self.llmclient,
                request=request,
                data=self.data,
                args=args,
                kwargs=kwargs,
            )

    def dispatch(self, request: HttpRequest, *args, name: Optional[str] = None, **kwargs):
        """
        Find the LLMClient, authorize the client, open the chat session, and pass the request to its handler.

        The rate limit is checked first, so that a throttled request neither opens a chat session nor is recorded. The
        view's user profile, account and user become those of the LLMClient's owner. Only a ``POST`` opens a session,
        loads the plugins and sends the ``llmclient_called`` signal.

        :param request: The request.
        :param args: The url's positional arguments.
        :param name: The LLMClient's name, if the url contains it. It is used only if the LLMClient isn't found by id or
            host.
        :param kwargs: The url's keyword arguments, e.g. ``llmclient_id``.
        :returns: The handler's response, a ``429`` response if the request exceeds its rate limit, or a JSON error
            response if the LLMClient isn't found or ready, or the client may not prompt it.
        :raises SmarterLLMClientException: If the LLMClient was found, but its helper is missing.
        """
        # super().dispatch() doesn't count the request again.
        throttled = self.throttle(request)
        if throttled is not None:
            return throttled
        # DefaultLLMClientApiView has already read the id of a url that it handles.
        self._llmclient_id = kwargs.pop("llmclient_id", None) or self._llmclient_id
        # a url with an id is the platform's own api. A deployed LLMClient's host finds it by its host name.
        is_platform_url = bool(self._llmclient_id) or self.include_diagnostics
        if not self._find_llmclient(name) or self.llmclient is None:
            return self.error_response(request, PromptChatApiNotFoundError("LLMClient not found."))

        if self.llmclient_helper is None:
            raise SmarterLLMClientException(
                f"LLMClientHelper not found. name={self.name}, llmclient_id={self.llmclient_id}"
            )
        if not self.llmclient_helper.ready:
            return self.error_response(request, PromptChatApiNotReadyError("Could not initialize LLMClient object."))
        try:
            self.authorize(request, self.llmclient, self.llmclient_helper, is_platform_url=is_platform_url)
        except PromptChatApiError as e:
            return self.error_response(request, e)

        logger.info("%s", self.llmclient)
        if request.method == SmarterHttpMethods.POST:
            self._prepare_prompt(request, *args, **kwargs)

        return super().dispatch(request, *args, **kwargs)

    # pylint: disable=W0613
    def get(self, request, *args, name: Optional[str] = None, **kwargs):
        """
        Refuse the request, because a prompt must be sent with ``POST``.

        :param request: The request.
        :param args: The url's positional arguments.
        :param name: The LLMClient's name, if the url contains it.
        :param kwargs: The url's keyword arguments.
        :returns: A ``405`` response, whose ``Allow`` header is ``POST``.
        """

        return HttpResponseNotAllowed(permitted_methods=[SmarterHttpMethods.POST])

    # pylint: disable=W0613
    def post(self, request, *args, name: Optional[str] = None, **kwargs):
        """
        Send the request's messages to the LLMClient, and return the LLM's answer.

        The body is a :class:`~smarter.apps.backoffice.prompt.contract.models.PromptChatApiPromptRequest`. The handler
        of the session's provider runs the prompt, inside
        :func:`~smarter.apps.frontoffice.llmclient.prompting.context.prompt_context`, and the response is journaled.

        A client whose ``Accept`` header includes ``text/event-stream`` receives the prompt's progress, e.g. its LLM
        requests and tool calls, as Server-Sent Events while the prompt runs, and then the same JSON response in a final
        ``result`` event. See :mod:`smarter.apps.backoffice.prompt.progress`.

        :param request: The request.
        :param args: The url's positional arguments.
        :param name: The LLMClient's name, if the url contains it.
        :param kwargs: The url's keyword arguments.
        :returns: The JSON response, or a stream of events. The status is ``404`` if there is no LLMClient or session,
            ``400`` if the body is empty or isn't JSON, and otherwise the prompt's own, e.g. that of the LLM provider's
            error.
        :raises SmarterLLMClientException: If the session, or the LLMClient's owner, is missing, which is a bug.
        """

        # pylint: disable=C0415
        from smarter.apps.backoffice.harness.providers import (
            SmarterChatHarnessProtocol,
            smarter_compatible_client,
        )
        from smarter.apps.backoffice.prompt.experiments import session_settings

        if not self.llmclient:
            logger.error(
                "LLMClient not found. name=%s, llmclient_id=%s, session_key=%s",
                self.name,
                self.llmclient_id,
                self.session_key,
            )
            return self.error_response(request, PromptChatApiNotFoundError("LLMClient not found."))
        if self.chat_helper is None:
            logger.error(
                "PromptHelper not found. name=%s, llmclient_id=%s, session_key=%s",
                self.name,
                self.llmclient_id,
                self.session_key,
            )
            return self.error_response(request, PromptChatApiNotFoundError("The chat session was not found."))
        prompt = self.chat_helper.prompt
        if not prompt:
            raise SmarterLLMClientException(
                f"Prompt not found. This is a bug. name={self.name}, llmclient_id={self.llmclient_id}"
            )
        # the provider of the session's settings: the LLMClient's, or that of the variant of its A/B test that
        # answers the session. See smarter.apps.backoffice.prompt.experiments.
        settings = session_settings(prompt)
        handler: SmarterChatHarnessProtocol = smarter_compatible_client.get_smarter_harness(
            request=request, provider_name=settings.provider
        )
        # RequestMixin.data is more relaxed than the provider expects, so we validate here. A missing or
        # malformed body is the client's mistake: a 400, not an exception.
        prompt_data = self.data
        if not prompt_data or not isinstance(prompt_data, (dict, list)):
            logger.warning(
                "rejected a prompt whose body is empty or not JSON. name=%s, llmclient_id=%s, data_type=%s",
                self.name,
                self.llmclient_id,
                type(prompt_data).__name__,
            )
            return self.error_response(
                request, PromptChatApiBadRequestError("The prompt's body is empty, or isn't a JSON object.")
            )
        # likewise, AccountMixin.user can accept AnonymousUser, but providers expect a real User
        if not isinstance(self.user, User):
            raise SmarterLLMClientException(
                f"User is not a valid User instance. name={self.name}, llmclient_id={self.llmclient_id}, user_type={type(self.user)}"
            )
        user_profile = self.user_profile
        if not isinstance(user_profile, UserProfile):
            raise SmarterLLMClientException(
                f"UserProfile is not a valid UserProfile instance. request={self.smarter_request} name={self.name}, llmclient_id={self.llmclient_id}, session_key={self.session_key}, user_profile={user_profile}, user_profile_type={type(user_profile)}"
            )

        contract = self.forced_contract or requested_contract(request)

        # the prompt runs as the LLMClient's owner, self.user_profile, but its MCP servers learn who
        # sent it: the staff-only endpoint of this platform's MCPServer serves only its staff, and records
        # each call under the person who made it. See smarter.apps.backoffice.mcpserver.services.acting_user.
        prompting_user = get_resolved_user(request.user)
        # and the owner pays for it, except in the workbench, where whoever is prompting pays.
        prompting_user_profile = self.get_workbench_user_profile(request, prompting_user)
        # the Smarter API key that authenticated the prompt, if any, is charged too, and its budgets apply.
        smarter_api_key = authenticated_api_key(request)
        llmclient_locator = self.llmclient.record_locator
        end_user = self.end_user
        # the LLM may ask questions with options to pick from, if this client can display them.
        shows_content_choices = displays_content_choices(request)

        def complete() -> HttpResponse:
            """
            Run the prompt, and journal the result.

            :returns: The LLM's answer, as the version of the chat contract that the client requested describes it.
            """
            # the prompt's charges carry the key of its journal entry, and the entry the LLMClient's locator, which the
            # usage reports of its Provider join them by. See smarter.apps.core.journal.context.
            with journal_context(llmclient_locator):
                # the LLM's tools learn who is chatting, in which session, the visitor's profile and memories, and what
                # this client can display: see smarter.apps.frontoffice.llmclient.prompting.context.prompt_context.
                with prompt_context(
                    prompt,
                    acting=prompting_user,
                    end_user=end_user,
                    shows_content_choices=shows_content_choices,
                ):
                    response = handler(
                        user_profile,
                        prompt,
                        prompt_data,
                        plugins=self.plugins,
                        prompting_user_profile=prompting_user_profile,
                        smarter_api_key=smarter_api_key,
                    )
                body, status = self._prompt_response_body(response, contract)
                response = SmarterJournaledJsonResponse(
                    request=request,
                    data=body,
                    command=SmarterJournalCliCommands(SmarterJournalCliCommands.PROMPT),
                    thing=SmarterJournalThings(SmarterJournalThings.LLM_CLIENT),
                    status=status,
                    safe=False,
                )
                return response

        def on_error(e: Exception) -> HttpResponse:
            """
            Journal an exception that the prompt raised.

            :param e: The exception.
            :returns: A ``500`` response. Only the cli receives the exception's text and stack trace. Other clients
                receive a generic message.
            """
            return SmarterJournaledJsonErrorResponse(
                request=request,
                e=e,
                safe=False,
                thing=SmarterJournalThings(SmarterJournalThings.LLM_CLIENT),
                command=SmarterJournalCliCommands(SmarterJournalCliCommands.PROMPT),
                status=HTTPStatus.INTERNAL_SERVER_ERROR.value,
                stack_trace=traceback.format_exc(),
                # the exception's text is logged, and returned only to the cli.
                description=str(e) if self.include_diagnostics else "An error occurred while processing your prompt.",
                include_stack_trace=self.include_diagnostics,
            )

        # a client that accepts Server-Sent Events receives the prompt's progress, e.g. its tool
        # calls, while it runs, and then the same json response. See smarter.apps.backoffice.prompt.progress.
        if wants_event_stream(request):
            return prompt_event_stream_response(complete, on_error)
        return complete()

    def _prompt_response_body(
        self, response: "SmarterChatCompletionResponseType", contract: int
    ) -> tuple[SmarterDictType, int]:
        """
        Convert a prompt's result to the body of the API's response, in the requested version of the chat contract.

        :param response: The prompt's result, from the handler of the LLM provider.
        :param contract: The version of the contract, e.g. :data:`CHAT_CONTRACT_V2`.
        :returns: The body, and the HTTP status.
        """
        if not self.include_diagnostics:
            response = without_diagnostics(response)
        if contract == CHAT_CONTRACT_V2:
            data, error, status = prompt_result_v2(response)
            body: SmarterDictType = {SmarterJournalApiResponseKeys.DATA: data}
            if error:
                body[SmarterJournalApiResponseKeys.ERROR] = error
        else:
            # the prompt's own status, e.g. the status of the LLM provider's error response.
            status = (
                response.get("statusCode", HTTPStatus.OK.value) if isinstance(response, dict) else HTTPStatus.OK.value
            )
            body = {
                SmarterJournalApiResponseKeys.DATA: response,
            }
        return body, status
