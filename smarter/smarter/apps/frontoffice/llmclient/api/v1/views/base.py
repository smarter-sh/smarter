# pylint: disable=W0611
"""LLMClient api/v1/llmclients base view, for invoking a LLMClient."""

import traceback
from functools import cached_property
from http import HTTPStatus
from typing import TYPE_CHECKING, List, Optional
from urllib.parse import urlparse

from django.contrib.auth import SESSION_KEY
from django.contrib.auth.models import User
from django.http import HttpRequest, HttpResponse, HttpResponseNotAllowed

from smarter.apps.backoffice.llmtool.chat_session import chat_session_context
from smarter.apps.backoffice.llmtool.end_user import end_user_context
from smarter.apps.backoffice.llmtool.plugin.base import PluginBase
from smarter.apps.backoffice.mcpserver.services import acting_user
from smarter.apps.backoffice.prompt.content_choices import content_choices_context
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
from smarter.apps.backoffice.prompt.contract.const import CHAT_CONTRACT_V2
from smarter.apps.backoffice.prompt.models import PromptHelper
from smarter.apps.backoffice.prompt.progress import (
    prompt_event_stream_response,
    wants_event_stream,
)
from smarter.apps.backoffice.visitor.memories import (
    load_visitor_memories,
    visitor_memories_context,
)
from smarter.apps.backoffice.visitor.personalization import (
    load_visitor_profile,
    visitor_profile_context,
)
from smarter.apps.backoffice.visitor.visitors import link_visitor
from smarter.apps.core.account.models import get_resolved_user
from smarter.apps.core.account.models.user_profile import UserProfile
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
    LLMClientHelper,
    LLMClientPlugin,
)
from smarter.apps.frontoffice.llmclient.signals import llmclient_called
from smarter.common.conf import smarter_settings
from smarter.common.const import SmarterHttpMethods
from smarter.common.utils import is_authenticated_request
from smarter.lib import logging
from smarter.lib.django.views import SmarterOptionallyAuthenticatedApiView
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

if TYPE_CHECKING:
    from smarter.apps.backoffice.provider.services.text_completion.lib.protocols import (
        SmarterChatCompletionResponseType,
    )

base_logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])
logger = base_logger


# pylint: disable=too-many-instance-attributes
class LLMClientApiBaseViewSet(SmarterOptionallyAuthenticatedApiView):
    """
    Base viewset for all LLMClient API endpoints.

    This class serves as the foundational viewset for all llmclient-related APIs in the Smarter platform,
    including prompt completions that leverage the Smarter LLM Tool Call Plugin architecture.

    **Key Responsibilities:**

    - **API Key Authentication and Request Validation:**
      Enforces authentication for all API requests, rejecting those without a valid API key.

    - **Lifecycle Management:**
      Handles initialization of Account, LLMClient, LLMClientHelper, and PromptHelper objects, and manages request dispatching
      and routing to the appropriate handler methods.

    - **Plugin Discovery and Extensibility:**
      Discovers and initializes plugins for llmclient extensibility, supporting the Smarter LLM Tool Call Plugin architecture.

    - **Logging and Observability:**
      Provides robust logging and observability for all major lifecycle events, including error handling.

    **Django Integration:**

    - Subclasses Django's view-template system (not DRF), participating in the standard request/response lifecycle.
    - Overrides and extends methods such as ``setup()``, ``dispatch()``, ``get()``, and ``post()`` to provide llmclient-specific logic.
    - CSRF-exempt to support API clients.

    **Prompt Completion & LLM Tool Call Plugins:**

    - This base view is designed to support prompt completion endpoints that utilize Smarter's LLM Tool Call Plugin architecture.
    - Plugins can be discovered and invoked as part of the llmclient's response generation, enabling extensible and dynamic tool use.

    **Examples:**

        - ``https://customer-support.3141-5926-5359.api.example.com/``
        - ``https://platform.smarter/workbench/example/``
        - ``https://platform.smarter/api/v1/workbench/1/prompt/``

    **Notes:**

    - Intended to be subclassed by concrete llmclient API views.
    - Provides robust error handling and logging for all major operations.
    - Authentication is enforced by default.
    - CSRF-exempt for API compatibility.

    **See Also:**
        - Django REST Framework View lifecycle: https://www.django-rest-framework.org/api-guide/views/#view-initialization
        - SmarterRequestMixin for request context management.
        - LLMClientHelper and PromptHelper for llmclient and prompt session logic.
        - Smarter LLM Tool Call Plugin architecture documentation.
    """

    _llmclient_id: Optional[int] = None
    _llmclient_helper: Optional[LLMClientHelper] = None
    _chat_helper: Optional[PromptHelper] = None
    _name: Optional[str] = None

    http_method_names: list[str] = ["get", "post", "options"]
    plugins: Optional[List[PluginBase]] = None
    end_user: Optional[EndUser] = None
    """The user of the application that embeds the chat, or None for an anonymous session."""
    include_diagnostics: bool = False
    """
    Return the complete requests to and responses from the LLM, and the stack traces of errors.

    The cli passes ``as_view(include_diagnostics=True)``. A browser never receives them. See
    :func:`smarter.apps.backoffice.prompt.contract.builders.without_diagnostics`.
    """

    forced_contract: Optional[int] = None
    """
    The version of the contract to return, whatever the request asks for.

    The cli passes
    ``as_view(forced_contract=CHAT_CONTRACT_V1)``, because its clients parse version 1.
    """

    def error_response(self, request, error: PromptChatApiError) -> SmarterJournaledJsonErrorResponse:
        """
        The prompt api's error response, the same shape for every error.

        See :func:`~smarter.apps.backoffice.prompt.contract.builders.chat_error_response`.

        :param request: The request.
        :type request: ASGIRequest
        :param error: The error.
        :type error: PromptChatApiError
        :returns: The error response, without a stack trace.
        :rtype: SmarterJournaledJsonErrorResponse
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
        Returns the llmclient ID.

        :return: The llmclient ID.
        :rtype: Optional[int]
        """
        return self._llmclient_id

    @property
    def chat_helper(self) -> Optional[PromptHelper]:
        """
        Returns the PromptHelper instance.

        Lazily initializes the PromptHelper if it hasn't been created yet.

        The helpers are tested with ``is not None``, never by truthiness: PromptHelper and
        LLMClientHelper are SmarterRequestMixins, whose ``__bool__`` is their readiness, and a
        helper for an anonymous request on a deployed LLMClient's host is never ready.

        :return: The PromptHelper instance.
        :rtype: Optional[PromptHelper]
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
                f"PromptHelper not found. request={self.smarter_request} name={self.name}, llmclient_id={self.llmclient_id}, session_key={self.session_key}, user_profile={self.user_profile}"
            )

        return self._chat_helper

    @property
    def llmclient_helper(self) -> Optional[LLMClientHelper]:
        """
        Returns the LLMClientHelper instance.

        Lazily initializes the LLMClientHelper if it hasn't been created yet.

        :return: The LLMClientHelper instance.
        :rtype: Optional[LLMClientHelper]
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
                f"LLMClient not found. request={self.smarter_request} name={self.name}, llmclient_id={self.llmclient_id}, session_key={self.session_key}, user_profile={self.user_profile}"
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
        Returns the name of the llmclient.

        :return: The name of the llmclient.
        :rtype: Optional[str]
        """
        if self._name:
            return self._name
        self._name = self._llmclient_helper.name if self._llmclient_helper is not None else None
        return self._name

    @property
    def llmclient(self):
        """
        Returns the LLMClient instance.

        :return: The LLMClient instance.
        :rtype: Optional[LLMClient]
        """
        return self.llmclient_helper.llmclient if self.llmclient_helper is not None else None

    @cached_property
    def formatted_class_name(self) -> str:
        """
        Returns the class name in a formatted string along with the name of this mixin.

        It depends only on the instance's identity, so it is formatted once.

        :return: Formatted class name string.
        :rtype: str
        """
        class_name = f"{__name__}.{LLMClientApiBaseViewSet.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    @property
    def is_web_platform(self):
        """
        Determine if the request is from the web platform domain.

        :return: True if the request is from the web platform domain, False otherwise.
        :rtype: bool
        """
        host = self.smarter_request.get_host() if self.smarter_request else ""
        if host in smarter_settings.environment_platform_domain:
            return True
        return False

    def is_workbench_request(self, request: HttpRequest, prompting_user) -> bool:
        """
        Whether the prompt comes from the web console's workbench.

        The workbench prompts on the platform's own host, as the user who is logged in to the web
        console: its session's user is the request's user. A deployed LLMClient is prompted on its
        own host or custom domain, and the cli and the SDKs authenticate with an api key, which
        never logs a user in to a session.

        :param request: The prompt's request.
        :param prompting_user: The request's user, resolved by ``get_resolved_user()``.
        :returns: True for a prompt from the workbench.
        :rtype: bool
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
        Return the profile of the person who prompts from the workbench, who is charged for it.

        A prompt is charged to the LLMClient's owner, once it is deployed, except in the web
        console's workbench, where the person who is developing or trying the LLMClient pays for
        their own prompts. Either way, the prompt runs with the owner's provider, plugins and
        secrets. The profile is the one that the person chose in the web console's user menu, else
        their newest.

        :param request: The prompt's request.
        :param prompting_user: The request's user, resolved by ``get_resolved_user()``.
        :returns: The workbench user's profile, or None for any other prompt, or a user without a
            profile. The prompt is then charged to the LLMClient's owner.
        :rtype: Optional[UserProfile]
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

    def helper_logger(self, message: str):
        """
        Create a log entry.

        :param message: The message to log.
        :type message: str
        """
        logger.debug("%s", message)

    def setup(self, request: HttpRequest, *args, **kwargs):
        """
        Set up the LLMClient API base viewset for request processing.

        This method is called as part of the Django REST Framework (DRF) view lifecycle,
        immediately after the view instance is created and before the request is dispatched
        to the appropriate handler method (such as ``get()`` or ``post()``).

        The primary responsibilities of this method are to:

        - Initialize the :class:`SmarterRequestMixin` with the current request and any additional arguments.
        - Prepare and set up the :class:`LLMClientHelper` and :class:`PromptHelper` instances, which are used
          throughout the request lifecycle for llmclient-specific logic and prompt session management.
        - Log key setup events for observability and debugging.

        Parameters
        ----------
        request : HttpRequest
            The HTTP request object provided by Django, containing all request data, headers, and user context.

        *args
            Additional positional arguments passed to the view.

        **kwargs
            Additional keyword arguments passed to the view, often including URL parameters.

        Notes
        -----
        - This method is a critical integration point with DRF's request/response lifecycle.
        - It ensures that all necessary context and helper objects are available before
          the main handler methods are called.
        - Subclasses may override this method to provide additional setup logic, but should
          always call ``super().setup()`` to preserve base functionality.

        See Also
        --------
        - Django REST Framework View lifecycle: https://www.django-rest-framework.org/api-guide/views/#view-initialization
        - SmarterRequestMixin for request context management.
        - LLMClientHelper and PromptHelper for llmclient and prompt session logic.
        """
        super().setup(request, *args, **kwargs)

    def authorize(
        self, request: HttpRequest, llmclient: LLMClient, llmclient_helper: LLMClientHelper, is_platform_url: bool
    ) -> None:
        """
        Check that the request may prompt the LLMClient, and set :attr:`end_user`, whose chat session it is.

        It must run before :attr:`chat_helper`, which opens the session.

        :param request: The prompt's request.
        :param llmclient: The LLMClient.
        :param llmclient_helper: Its helper.
        :param is_platform_url: Whether the request is to the platform's own api, rather than a deployed LLMClient's host.
        :raises PromptChatApiError: If it may not: the error response to return.
        """
        is_authenticated = is_authenticated_request(request)
        if not is_authenticated and not llmclient.deployed:
            # anonymous clients may prompt deployed LLMClients only. Their prompts run, and are
            # charged, as the LLMClient's owner. See dispatch()'s first lines.
            raise PromptChatApiNotFoundError("LLMClient not found.")
        if llmclient_helper.is_authentication_required and not is_authenticated:
            raise PromptChatApiForbiddenError("Forbidden. Please provide a valid API key.")
        if llmclient.is_hidden_from(get_resolved_user(request.user)):
            # a 404, as for an LLMClient that doesn't exist, so that a private or staff-only one can't be discovered.
            raise PromptChatApiNotFoundError("LLMClient not found.")
        is_platform_request = is_platform_url and is_authenticated
        self.end_user = authenticate_end_user(request, llmclient, is_platform_request=is_platform_request)

    def dispatch(self, request: HttpRequest, *args, name: Optional[str] = None, **kwargs):
        """
        Dispatch method for the LLMClient API base viewset.

        This method is invoked as part of the Django REST Framework (DRF) view lifecycle.
        It is responsible for preparing the viewset for request processing, including
        initializing the LLMClientHelper and PromptHelper instances, setting up the request context,
        and logging relevant information for observability and debugging.

        The dispatch method performs the following key actions:

        - Extracts and sets the llmclient ID from the URL parameters, if present.
        - Initializes the LLMClient and Account context for the request.
        - Validates the existence and readiness of the LLMClientHelper and LLMClient instances.
        - Handles error conditions such as missing or invalid llmclient configuration, returning
          appropriate HTTP error responses.
        - Loads and attaches plugins for the llmclient, if available.
        - Emits signals and logs key request metadata for auditing and debugging.
        - Calls the parent class's dispatch method to continue the DRF request/response lifecycle.

        Parameters
        ----------
        request : HttpRequest
            The HTTP request object provided by Django, containing all request data, headers, and user context.

        *args
            Additional positional arguments passed to the view.

        name : Optional[str]
            The name of the llmclient, if provided as a URL parameter.

        **kwargs
            Additional keyword arguments passed to the view, often including URL parameters.

        Returns
        -------
        JsonResponse or HttpResponse
            A Django JsonResponse or HttpResponse object representing the result of the request,
            or an error response if initialization fails.

        Notes
        -----
        - This method is a critical integration point with DRF's request/response lifecycle.
        - It ensures that all necessary context, helpers, and plugins are available before
          the main handler methods are called.
        - Subclasses may override this method to provide additional dispatch logic, but should
          always call ``super().dispatch()`` to preserve base functionality.

        See Also
        --------
        - Django REST Framework View dispatch: https://www.django-rest-framework.org/api-guide/views/#view-methods
        - LLMClientHelper and PromptHelper for llmclient and prompt session logic.
        """
        self._llmclient_id = kwargs.get("llmclient_id")
        # a url with an id is the platform's own api. A deployed LLMClient's host finds it by its host name.
        is_platform_url = bool(self._llmclient_id) or self.include_diagnostics
        if self._llmclient_id:
            kwargs.pop("llmclient_id")
        if self.llmclient and self.llmclient.user_profile:
            if self._user_profile != self.llmclient.user_profile:
                self._user_profile = self.llmclient.user_profile
                self._account = self.llmclient.user_profile.account
                self._user = self.llmclient.user_profile.user
        else:
            self._name = self._name or name
        if not self.llmclient:
            logger.warning(
                "Could not initialize LLMClientHelper url: %s, name: %s, user: %s, account: %s, id: %s",
                self.url,
                self.name,
                self.user,
                self.account,
                self.llmclient_id,
            )
            return self.error_response(request, PromptChatApiNotFoundError("LLMClient not found."))

        if self.llmclient_helper is None:
            raise SmarterLLMClientException(
                f"LLMClientHelper not found. request={self.smarter_request} name={self.name}, llmclient_id={self.llmclient_id}, session_key={self.session_key}, user_profile={self.user_profile}"
            )
        if not self.llmclient_helper.ready:
            return self.error_response(request, PromptChatApiNotReadyError("Could not initialize LLMClient object."))
        try:
            self.authorize(request, self.llmclient, self.llmclient_helper, is_platform_url=is_platform_url)
        except PromptChatApiError as e:
            return self.error_response(request, e)

        self.plugins = LLMClientPlugin().plugins(llmclient=self.llmclient)

        if self.llmclient_helper.is_llmclient and self.chat_helper is not None:
            llmclient_called.send(
                sender=self.__class__,
                llmclient=self.llmclient,
                request=request,
                data=self.data,
                args=args,
                kwargs=kwargs,
            )

        return super().dispatch(request, *args, **kwargs)

    # pylint: disable=W0613
    def get(self, request, *args, name: Optional[str] = None, **kwargs):
        """
        GET request handler for the Smarter Prompt API.

        Currently, GET requests are not supported and will return a message indicating that POST should be used
        instead.

        :param request: The HTTP request object.
        :type request: ASGIRequest
        :return: A JsonResponse indicating that GET is not supported.
        :rtype: JsonResponse
        """

        return HttpResponseNotAllowed(permitted_methods=[SmarterHttpMethods.POST])

    # pylint: disable=W0613
    def post(self, request, *args, name: Optional[str] = None, **kwargs):
        """
        POST request handler for the Smarter Prompt API.

        This method processes POST requests to the llmclient API endpoint. It determines which
        LLMClient instance to use based on the request's host, supporting both default API domains
        and custom domains. The logic ensures that the correct LLMClient is selected for each request,
        and that all necessary context and helpers are available for downstream processing.

        Hostname Resolution
        -------------------
        The LLMClient instance is determined by parsing the request host. There are two supported formats:

        1. **URL with default API domain**
            Example: ``https://customer-support.3141-5926-5359.api.example.com/llm-client/``
            - ``customer-support``: The llmclient's name.
            - ``3141-5926-5359``: The llmclient's account number.
            - ``api.example.com``: The default API domain.

        2. **URL with custom domain**
            Example: ``https://api.example.com/llm-client/``
            - ``api.example.com``: The llmclient's custom domain.
            - The custom domain must be verified (``CustomDomain.verification_status == "Verified"``).

        The LLMClient instance hostname is determined by:
        ``llmclient.hostname == llmclient.custom_domain or llmclient.default_host``

        Processing Steps
        ----------------
        - Logs key request and context information for observability.
        - Validates that a LLMClient instance is available; returns an error response if not found.
        - Retrieves the appropriate prompt provider handler for the LLMClient.
        - Ensures a valid PromptHelper instance is available; returns an error response if not found.
        - Invokes the prompt provider handler with the prompt session, request data, plugins, and user context.
        - Wraps the response in a ``SmarterJournaledJsonResponse`` for consistent API output.

        Parameters
        ----------
        request : ASGIRequest
            The HTTP request object provided by Django, containing all request data, headers, and user context.

        *args
            Additional positional arguments passed to the view.

        name : Optional[str]
            The name of the llmclient, if provided as a URL parameter.

        **kwargs
            Additional keyword arguments passed to the view, often including URL parameters.

        Returns
        -------
        SmarterJournaledJsonResponse
            A structured JSON response containing the result of the prompt operation, or an error response
            if the LLMClient or PromptHelper could not be initialized.

        Notes
        -----
        - This method is a critical integration point for llmclient conversations in the Smarter platform.
        - It enforces domain-based routing and robust error handling for missing or invalid llmclient context.
        - The response format is standardized for journaling and auditing purposes.
        - A client whose Accept header includes ``text/event-stream`` receives the prompt's
          progress (LLM requests, tool, plugin and MCP server calls) as Server-Sent Events while
          it runs, and then the same JSON response in a final ``result`` event. See
          :mod:`smarter.apps.backoffice.prompt.progress`.

        See Also
        --------
        - Django REST Framework APIView: https://www.django-rest-framework.org/api-guide/views/
        - SmarterJournaledJsonResponse for response structure.
        - LLMClientHelper and PromptHelper for llmclient and prompt session logic.
        """

        # pylint: disable=C0415
        from smarter.apps.backoffice.prompt.experiments import session_settings
        from smarter.apps.backoffice.provider.services.text_completion.providers import (
            SmarterChatHarnessProtocol,
            smarter_compatible_client,
        )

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
                f"Prompt not found. This is a bug. request={self.smarter_request} name={self.name}, llmclient_id={self.llmclient_id}, session_key={self.session_key}, user_profile={self.user_profile}"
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
                f"User is not a valid User instance. request={self.smarter_request} name={self.name}, llmclient_id={self.llmclient_id}, session_key={self.session_key}, user_profile={self.user_profile}, user_type={type(self.user)}"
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
        # the profile of the visitor whom the session names, if they agreed to one, personalizes the prompt. See
        # smarter.apps.backoffice.visitor.personalization.
        visitor_profile = load_visitor_profile(prompt)
        # and the facts that the LLMClient remembers about them, if it does. See smarter.apps.backoffice.visitor.memories.
        visitor_memories = load_visitor_memories(prompt)
        # the LLM's tools learn which chat session they answer, e.g. to record the files that they showed in it. See
        # smarter.apps.backoffice.llmtool.chat_session.
        chat_session_id = prompt.id if prompt is not None else None

        def complete() -> HttpResponse:
            # the prompt's charges carry the key of its journal entry, and the entry the LLMClient's locator, which the
            # usage reports of its Provider join them by. See smarter.apps.core.journal.context.
            with journal_context(llmclient_locator):
                # the LLM's tools learn who is chatting in an authenticated session: see smarter.apps.backoffice.llmtool.end_user.
                # and the LLM may ask questions with options to pick from, if this client can display them.
                with (
                    acting_user(prompting_user),
                    end_user_context(end_user),
                    chat_session_context(chat_session_id),
                    visitor_profile_context(visitor_profile),
                    visitor_memories_context(visitor_memories),
                    content_choices_context(displays_content_choices(request)),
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
        Shape a prompt's result into the body of the chat api's response, in the requested contract.

        :param response: The prompt's result, from the LLM provider's harness.
        :param contract: The chat contract that the client requested, e.g. :data:`CHAT_CONTRACT_V2`.
        :returns: The response's body, and its HTTP status.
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
