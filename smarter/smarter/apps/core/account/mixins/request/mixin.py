"""
The last layer of the request mixin: :class:`SmarterRequestMixin`, the class that views and brokers inherit from.

Whatever a request is for, Smarter has to answer the same questions first. Who sent it, and for which account do they
act? Which LLMClient is it for? To which conversation does it belong? A prompt can arrive at an LLMClient's own web
address, from the web console's workbench, through the REST API or from the CLI, and each of these writes the answers
differently. An object that inherits from this class reads them from the same properties in every case.

**What it provides**

The other modules of the package each read one part of a request. This one combines them in
:class:`SmarterRequestMixin`, and adds:

- **The construction**: from a request, a user, an account or a user profile, in any combination, or without a request
  that a view passes later with :meth:`~SmarterRequestMixin.smarter_request_setup`.
- **The readiness**: :attr:`~SmarterRequestMixin.srm_ready` tells whether both the sender and the request are known.
- **A description**: :meth:`~SmarterRequestMixin.to_json` returns everything that is known, for diagnosing a problem.
- **Internal requests**: :meth:`~SmarterRequestMixin.set_is_internal_api_request` marks a request that one of Smarter's
  own views makes to the CLI's API, for a user who is already signed in. The API then skips its token authentication.

**How it works**

For example, a visitor asks a public LLMClient a question on its own web address, without signing in:

1. The LLMClient's view creates a :class:`~smarter.apps.backoffice.prompt.models.PromptHelper` with the request. It
   inherits from this class.
2. The layers below parse the URL, ``http://example.3141-5926-5359.api.localhost:9357/prompt/``. It names the LLMClient
   ``example`` and the account ``3141-5926-5359``.
3. The visitor is anonymous, so
   :meth:`~smarter.apps.core.account.mixins.request.routes.SmarterRequestRoutesMixin.eval_llmclient_url` uses the
   account of the URL, and its administrator as the user. The request now belongs to somebody.
4. ``srm_ready`` is True, although nobody has signed in, and the helper can identify the LLMClient and the account.

**Rules**

- Step 3 happens only if the request is passed to the constructor, not if a view passes it later.
- An object without a user isn't ready. That is normal for an anonymous request, so it is logged at DEBUG only.
- The mark of an internal request is an attribute of the Python object, not a header, so no client can set it. The base
  views remove it from every incoming request. No view of the platform currently sets it.
"""

from datetime import datetime
from typing import Optional
from urllib.parse import ParseResult

from django.http import HttpRequest
from rest_framework.request import Request as RestFrameworkRequest

from smarter.apps.core.account.mixins.account import AccountMixin, UserType
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.common.const import SMARTER_IS_INTERNAL_API_REQUEST
from smarter.common.exceptions import SmarterValueError
from smarter.common.utils import mask_string
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

from .session import SmarterRequestSessionMixin
from .utils import SMARTER_REQUEST_CLASSES, should_log

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class SmarterRequestMixin(SmarterRequestSessionMixin):
    """
    Everything that a view or a broker needs to know about its request, whichever kind of Smarter URL it came to.

    It adds the request to :class:`~smarter.apps.core.account.mixins.account.AccountMixin`: the URL, the LLMClient that
    the URL names, the body and the prompt session, along with the user, the account and the user profile. Smarter's
    base views, :class:`~smarter.apps.core.manifest.broker.AbstractBroker` and the helpers of LLMClients and prompts
    inherit from it. It works with any request, but most of its properties describe LLMClient URLs.

    **How it is created**

    Django constructs a view before the request exists, so the request is optional. A view passes it later, by calling
    :meth:`smarter_request_setup` from its own ``setup()``. Each property is computed when it is first read.

    **The LLMClient URLs that it recognizes**

    1. A deployed LLMClient's own host (:attr:`is_llmclient_named_url`). It can be public.

       - ``http://example.3141-5926-5359.api.localhost:9357/``
       - ``http://example.3141-5926-5359.api.localhost:9357/config/``
       - ``http://example.3141-5926-5359.api.localhost:9357/prompt/``

    2. The sandbox of the web console's workbench (:attr:`is_llmclient_sandbox_url`).

       - ``http://localhost:9357/workbench/llm-clients/<str:hashed_id>/prompt/``
       - ``http://localhost:9357/workbench/llm-clients/<str:hashed_id>/config/``

    3. The REST API (:attr:`is_llmclient_smarter_api_url`), with the LLMClient's id or hashed id.

       - ``http://localhost:9357/api/v1/llm-clients/<str:hashed_id>/prompt/``
       - ``http://localhost:9357/api/v1/llm-clients/<str:hashed_id>/config/``

    4. The API of the CLI (:attr:`is_llmclient_cli_api_url`).

       - ``http://localhost:9357/api/v1/cli/prompt/<str:name>/``
       - ``http://localhost:9357/api/v1/cli/prompt/config/<str:name>/``

    **Where to start**

    - :attr:`srm_ready` tells whether both the request and the identity are complete.
    - :attr:`is_llmclient` tells whether the URL is one of the four kinds above.
    - :attr:`smarter_request_llmclient_id` and :attr:`smarter_request_llmclient_name` identify the LLMClient.
    - :attr:`data` is the parsed body, and :attr:`session_key` identifies the prompt session.

    **Rules**

    - An anonymous request to a deployed LLMClient's own host acts for the account in the URL, as the account's
      administrator. A caller who is signed in to another account keeps their own. See :meth:`eval_llmclient_url`.
    - A request without a user is not ready, which is normal for a public LLMClient, and is logged only at DEBUG.

    :param args: Positional arguments. A request, User, Account or UserProfile among them is used if the corresponding
        keyword argument is missing.
    :param request: The request, or None if it doesn't exist yet.
    :param kwargs: Keyword arguments, of which ``session_key``, ``user``, ``user_profile`` and ``account`` are read.
    :raises SmarterValueError: If the request's user isn't the given user.
    """

    # pylint: disable=W0613
    def __init__(self, *args, request: Optional[HttpRequest] = None, **kwargs):
        self._instance_id = id(self)
        self._smarter_request = None
        self._smarter_request_user = None
        self._timestamp = datetime.now()
        self._url = None
        self._url_account_number = None
        self._parsed_url = None
        self._params = None
        self._session_key = kwargs.pop("session_key", None)
        self._data = None
        self._cache_key = None
        self._srm_ready = False

        # Each of these is taken from its keyword argument, or else from the first positional
        # argument of its class.
        if not request:
            request = next((arg for arg in args if isinstance(arg, SMARTER_REQUEST_CLASSES)), None)
        # the arguments that are passed to the parent AccountMixin class.
        user = kwargs.pop("user", None)
        if not user:
            user = next((arg for arg in args if isinstance(arg, User)), None)
        if user:
            self._smarter_request_user = user
        user_profile = kwargs.pop("user_profile", None)
        if not user_profile:
            user_profile = next((arg for arg in args if isinstance(arg, UserProfile)), None)
        account = kwargs.pop("account", None)
        if not account:
            account = next((arg for arg in args if isinstance(arg, Account)), None)
        self._smarter_request = request
        AccountMixin.__init__(
            self,
            request=request,
            account=account,
            user=self._smarter_request_user,
            user_profile=user_profile,
            api_token=self.api_token,
        )
        if request:
            self.smarter_request = request
        else:
            return None

        if not self.smarter_request:
            raise SmarterValueError(
                f"{self.srm_formatted_class_name}.__init__() - did not find a request object. SmarterRequestMixin cannot be initialized."
            )

        # A deployed LLMClient's host is public: a caller who is signed in to another account keeps
        # its own account. Only an anonymous caller takes the url's account (see eval_llmclient_url).
        if self.parsed_url and self.is_llmclient_named_url:
            self._url_account_number = self.url_account_number

        self.eval_llmclient_url()
        self._srm_log_ready_status()

    def __str__(self) -> str:
        """
        Return a description of the instance, with its concrete class, request and user profile.

        :returns: The description.
        """
        return (
            f"{self.__class__.__name__}[{id(self)}](request={self.smarter_request}, user_profile={self.user_profile})"
        )

    def __repr__(self) -> str:
        """
        Return the same description as :meth:`__str__`.

        :returns: The description.
        """
        return self.__str__()

    def __bool__(self) -> bool:
        """
        Return whether the instance is ready.

        :returns: The value of :attr:`srm_ready`, or False if checking it raises, which is logged as an error.
        """
        try:
            return self.srm_ready
        # pylint: disable=broad-except
        except Exception as e:
            logger.error(
                "encountered an error while checking srm_ready: %s",
                e,
                exc_info=True,
            )
            return False

    def __hash__(self) -> int:
        """
        Return a hash of the URL and the user profile, consistent with :meth:`__eq__`.

        :returns: The hash.
        """
        return hash(
            (
                self.url,
                self.user_profile,
            )
        )

    def __eq__(self, other: object) -> bool:
        """
        Return whether another instance has the same URL and user profile.

        :param other: The object to compare with.
        :returns: True if they are equal, or ``NotImplemented`` if ``other`` is not a :class:`SmarterRequestMixin`.
        """
        if not isinstance(other, SmarterRequestMixin):
            return NotImplemented
        return self.url == other.url and self.user_profile == other.user_profile

    def smarter_request_setup(
        self, *args, request: Optional[HttpRequest] = None, user: Optional[UserType] = None, **kwargs
    ) -> None:
        """
        Give the instance its request and user, once a view has them.

        A view calls it from its own ``setup()``, after Django's ``View.setup()``. It isn't named
        ``setup()``, because Django's takes the request positionally, and a view inherits both.
        Setting the request parses its URL and authenticates its user. See
        :attr:`~smarter.apps.core.account.mixins.request.base.SmarterRequestBase.smarter_request`.

        :param args: Positional arguments passed to the parent's ``setup()``.
        :param request: The request.
        :param user: The request's user, or None if the request is anonymous.
        :param kwargs: Keyword arguments passed to the parent's ``setup()``.
        :raises SmarterValueError: If the request's URL can't be built, or its user isn't the user that is already set.
        """
        logger.debug(
            "called with args: %s, kwargs: %s, request: %s, user: %s",
            args,
            kwargs,
            request,
            user,
        )
        self.smarter_request = request
        super().setup(*args, user=user, **kwargs)

    @property
    def srm_ready(self) -> bool:
        """
        Return True if both the identity and the request are complete.

        The identity is complete if ``am_ready`` is True, and the request if its URL has been parsed. Once True, it
        stays True.

        :returns: True if the instance is ready. An anonymous request never is, unless its URL provides an account.
        """
        if self._srm_ready:
            return self._srm_ready
        # cheap and easy way to fail.
        if not self.am_ready:
            # AccountMixin is legitimately not ready for anonymous requests
            # (e.g. CORS preflight OPTIONS probes, unauthenticated callers).
            # That's an expected, routine state, not a problem, so this
            # doesn't warrant WARNING-level attention.
            logger.debug(
                "AccountMixin is not srm_ready. Cannot process request.",
            )
            return False
        if not isinstance(self.smarter_request, SMARTER_REQUEST_CLASSES):
            return False
        if not isinstance(self.parsed_url, ParseResult):
            logger.warning(
                "_parsed_url is not a ParseResult. Received %s. Cannot process request.",
                type(self._parsed_url).__name__,
            )
            return False
        if not isinstance(self.url, str):
            logger.warning(
                "_url is not a string. Received %s. Cannot process request.",
                type(self.url).__name__,
            )
            return False
        self._srm_ready = True
        return self._srm_ready

    @property
    def _srm_ready_state(self) -> str:
        """
        Return the state of :attr:`srm_ready` as text, for the log.

        :returns: The formatted word for ready or not ready.
        """

        return self.formatted_state_ready if self.srm_ready else self.formatted_state_not_ready

    def _srm_log_ready_status(self):
        """
        Log whether the instance is ready.

        A request that isn't ready is logged at WARNING only when something is wrong with the
        request itself. An anonymous caller, such as that of a deployed LLMClient's
        public ``/config/`` endpoint, leaves the identity incomplete by
        design, so that case is logged at DEBUG. The message is only built when it will be
        logged, because it reads the user profile.
        """
        ready = self.srm_ready
        is_debug = ready or not self.am_ready
        if is_debug and not logger.should_log(logging.DEBUG):
            return
        log = logger.debug if is_debug else logger.warning
        log(
            "is %s - %s - authenticated user: %s",
            self.formatted_state_ready if ready else self.formatted_state_not_ready,
            self.url if self._url else "URL not initialized",
            self.user_profile if self.user_profile else "Anonymous",
        )

    def log_ready_status(self) -> None:
        """
        Log the ready status of the instance, at INFO.

        :returns: None.
        """
        logger.info("is %s", self.ready_state)

    def to_json(self) -> SmarterDictType:
        """
        Return everything that is known about the request as a dictionary, for diagnostics.

        Reading it computes every property, and generates a session key if the request has none.

        :returns: The properties by name, with the ``Authorization`` header and the API key masked. ``data`` is the
            request's whole body, which can contain private data.
        """
        retval = {
            "srm_ready": self.srm_ready,
            "url": self.url,
            "session_key": self.session_key,
            "auth_header": self.auth_header[:10] + "****" if self.auth_header else None,
            "api_token": mask_string(self.api_token.decode()) if self.api_token else None,
            "data": self.data,
            "llmclient_id": self.smarter_request_llmclient_id,
            "llmclient_name": self.smarter_request_llmclient_name,
            "is_smarter_api": self.is_smarter_api,
            "is_llmclient": self.is_llmclient,
            "is_llmclient_smarter_api_url": self.is_llmclient_smarter_api_url,
            "is_llmclient_named_url": self.is_llmclient_named_url,
            "is_llmclient_sandbox_url": self.is_llmclient_sandbox_url,
            "is_llmclient_cli_api_url": self.is_llmclient_cli_api_url,
            "is_default_domain": self.is_default_domain,
            "path": self.path,
            "root_domain": self.root_domain,
            "subdomain": self.subdomain,
            "api_subdomain": self.api_subdomain,
            "domain": self.domain,
            "timestamp": self.timestamp.isoformat(),
            "unique_client_string": self.unique_client_string,
            "ip_address": self.ip_address,
            "user_agent": self.user_agent,
            "parsed_url": str(self.parsed_url) if self.parsed_url else None,
            "request": self.smarter_request is not None,
            "qualified_request": self.qualified_request,
            "url_path_parts": self.url_path_parts,
            "params": self.params,
            "uid": self.uid,
            "cache_key": self.cache_key,
            "is_config": self.is_config,
            "is_dashboard": self.is_dashboard,
            "is_workbench": self.is_workbench,
            "is_environment_root_domain": self.is_environment_root_domain,
            **super().to_json(),
        }
        return self.sorted_dict(retval)

    def is_internal_api_request(self, request: HttpRequest) -> bool:
        """
        Return whether a request is internal: made by one of Smarter's own views to Smarter's own API.

        The CLI's API skips token authentication for such a request, because its user has already signed in to the web
        console. The flag is an attribute of the request object, which a client can't set.

        :param request: The request.
        :returns: True if :meth:`set_is_internal_api_request` marked it as internal.
        """
        retval = getattr(request, SMARTER_IS_INTERNAL_API_REQUEST, False)
        logger.debug(
            "request %s internal API request: %s",
            request,
            retval,
        )
        return retval

    def set_is_internal_api_request(self, request: HttpRequest, value: bool = True) -> HttpRequest:
        """
        Mark a request as internal, or as not internal.

        The base views mark each incoming request as not internal in their ``setup()``. See
        :meth:`is_internal_api_request`.

        :param request: The Django request object, or a DRF request, whose wrapped Django request
            is flagged too.
        :param value: True for an internal request.
        :returns: The same request.
        :raises SmarterValueError: If ``request`` is not a Django ``HttpRequest`` or a DRF ``Request``.
        """
        if not isinstance(request, (HttpRequest, RestFrameworkRequest)):
            raise SmarterValueError(f"Expected request to be an instance of HttpRequest, got {type(request).__name__}")

        logger.debug(
            "setting request %s internal API request to: %s",
            request.path,
            value,
        )
        setattr(request, SMARTER_IS_INTERNAL_API_REQUEST, value)
        if isinstance(request, RestFrameworkRequest):
            # a DRF Request that is passed on to a nested Django view: flag the wrapped HttpRequest too.
            setattr(request._request, SMARTER_IS_INTERNAL_API_REQUEST, value)  # pylint: disable=protected-access
        return request
