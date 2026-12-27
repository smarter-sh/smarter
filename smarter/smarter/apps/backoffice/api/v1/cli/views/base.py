"""
The base class of the cli api's views, and how the cli api turns an exception into an error response.

Every view under ``/api/v1/cli/`` is a :class:`CliBaseApiView`. It authenticates the request, reads the command, the
kind, the resource's name and the manifest from it, and finds the broker of the kind, so that a view only has to call
one of the broker's methods. An exception that a view doesn't handle becomes a journaled JSON error response, in these
steps:

1. :func:`http_status_for_exception` chooses the HTTP status: 4xx if the client is at fault, e.g. for an invalid
   manifest, or 5xx if the platform is.
2. :func:`describe_exception` writes the description of the error.
3. :func:`bug_report_note` adds, for a 500, a note that asks the client to report the bug.
"""

import re
import traceback
from functools import cached_property
from http import HTTPStatus
from typing import Optional, Type, Union

import yaml
from django.conf import settings
from django.contrib.auth import SESSION_KEY
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.handlers.asgi import ASGIRequest
from django.http import HttpRequest
from pydantic import ValidationError as PydanticValidationError
from rest_framework.authentication import BaseAuthentication, SessionAuthentication
from rest_framework.exceptions import AuthenticationFailed, NotAuthenticated
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from smarter.apps.backoffice.api.v1.cli.brokers import Brokers
from smarter.apps.backoffice.api.v1.manifests.version import SMARTER_API_VERSION
from smarter.apps.core.account.mixins.request import SmarterRequestMixin
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonErrorResponse
from smarter.apps.core.manifest.broker import AbstractBroker
from smarter.apps.core.platform.api.helpers import SmarterAuthenticatedPermissionClass
from smarter.apps.core.platform.api.token_authentication import (
    SmarterTokenAuthentication,
)
from smarter.apps.core.platform.sam.apps import raise_if_kind_disabled
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.core.platform.signals import (
    api_request_completed,
    api_request_failed,
    api_request_initiated,
)
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import (
    SmarterBusinessRuleViolationError,
    SmarterConfigurationError,
    SmarterException,
    SmarterIlligalInvocationError,
    SmarterInvalidApiKeyError,
    SmarterValueError,
)
from smarter.common.utils import is_authenticated_request, mask_string
from smarter.lib import json, logging
from smarter.lib.django.token_generators import SmarterTokenError
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.broker import (
    SAMBrokerError,
    SAMBrokerInternalError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
    SAMBrokerNotReadyError,
    SAMBrokerPermissionError,
    SAMBrokerReadOnlyError,
)
from smarter.lib.manifest.exceptions import SAMBadRequestError, SAMValidationError
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.API_LOGGING])

BUG_REPORT = (
    "Encountered an unexpected error. "
    f"This is a bug. Please contact {smarter_settings.platform_branding_support_email} "
    f"and/or report to {smarter_settings.repository_url}/issues."
)
"""
The note that asks the client to report a bug, in the response to a request that failed with a 500.

It is sent to the client only, never logged. See :func:`bug_report_note`.
"""


class APIV1CLIViewError(SmarterException):
    """An error of a cli api view.

    It is the base class of the others, and is answered with a 500 by itself.
    """

    @property
    def get_formatted_err_message(self):
        """Return the heading of this error's message."""
        return "Smarter api v1 command-line interface error"


class SmarterAPIV1CLIViewNotAuthenticatedError(APIV1CLIViewError):
    """The request is not authenticated, e.g. because its API key is invalid.

    It is answered with a 403.
    """

    @property
    def get_formatted_err_message(self):
        """Return the heading of this error's message."""
        return "Smarter api v1 command-line interface error: not authenticated"


class APIV1CLIViewBadRequestError(APIV1CLIViewError):
    """The request is wrong, e.g. its manifest is invalid.

    It is answered with a 400.
    """

    @property
    def get_formatted_err_message(self):
        """Return the heading of this error's message."""
        return "Smarter api v1 command-line interface error: bad request"


class APIV1CLIViewNotFoundError(APIV1CLIViewError):
    """
    The request is for something that doesn't exist, e.g. the user profile of an API key's user.

    It is answered with a 404.
    """

    @property
    def get_formatted_err_message(self):
        """Return the heading of this error's message."""
        return "Smarter api v1 command-line interface error: not found"


# errors that are the client's fault, e.g. an invalid manifest, and that are therefore a 400.
CLIENT_ERRORS: tuple[Type[BaseException], ...] = (
    PydanticValidationError,
    DjangoValidationError,
    yaml.YAMLError,
    SAMValidationError,
    SAMBadRequestError,
    SmarterValueError,
    SmarterIlligalInvocationError,
    SmarterBusinessRuleViolationError,
    APIV1CLIViewBadRequestError,
)
"""The exceptions that are the client's fault, e.g. an invalid manifest, and so are answered with a 400."""

MAX_INPUT_LENGTH = 80
"""The most characters of an invalid value that a validation error's description quotes."""

CLI_COMMAND_PATTERN = re.compile(r"/cli/([^/]+)/")
"""Finds the command in the url of a cli api request, e.g. ``apply`` in ``/api/v1/cli/apply/``."""


def exception_chain(e: BaseException) -> list[BaseException]:
    """
    Return an exception and its causes, outermost first.

    A cause is the exception after ``from`` in ``raise ... from ...``.

    :param e: The exception.
    :returns: The exception, its cause, the cause's cause, and so on.
    """
    retval: list[BaseException] = []
    while e is not None and e not in retval:
        retval.append(e)
        e = e.__cause__  # type: ignore[assignment]
    return retval


def client_error_in(e: BaseException) -> Optional[BaseException]:
    """
    Return the first of an exception and its causes that is the client's fault.

    :param e: The exception.
    :returns: The exception that is one of :data:`CLIENT_ERRORS`, or None if there is none.
    """
    return next((err for err in exception_chain(e) if isinstance(err, CLIENT_ERRORS)), None)


def format_validation_error(e: BaseException) -> str:
    """
    Describe a validation error in one line, for a person to read.

    A Pydantic error is described with the path of each invalid value, what is wrong with it, and the value, cut to
    :data:`MAX_INPUT_LENGTH` characters:

    .. code-block:: text

        SAMSecret is not valid. metadata.name: Input should be a valid string (got 42)

    :param e: The error. One that isn't a Pydantic or Django validation error is described by its own message.
    :returns: The description.
    """
    if isinstance(e, PydanticValidationError):
        problems = []
        for error in e.errors():
            location = ".".join(str(part) for part in error.get("loc", ())) or e.title
            problem = f"{location}: {error.get('msg')}"
            if "input" in error and not isinstance(error["input"], dict):
                value = repr(error["input"])
                if len(value) > MAX_INPUT_LENGTH:
                    value = value[:MAX_INPUT_LENGTH] + "..."
                problem += f" (got {value})"
            problems.append(problem)
        return f"{e.title} is not valid. " + "; ".join(problems)
    if isinstance(e, DjangoValidationError):
        if hasattr(e, "error_dict"):
            return "; ".join(f"{field}: {' '.join(messages)}" for field, messages in e.message_dict.items())
        return " ".join(e.messages)
    return str(e)


def http_status_for_exception(e: BaseException) -> int:
    """
    Return the HTTP status of the response to a request that raised an exception.

    Exceptions are matched by class, including their subclasses, so that a broker's own error class is treated as the
    :class:`~smarter.lib.manifest.broker.SAMBrokerError` that it inherits from. A broker error that was raised from an
    exception that isn't the client's fault, e.g. a database error, is a 500.

    :param e: The exception.
    :returns: The status, e.g. 404. It is 500 for any exception that isn't known.
    """
    if isinstance(e, SAMBrokerInternalError):
        return HTTPStatus.INTERNAL_SERVER_ERROR.value
    if isinstance(e, SAMBrokerNotImplementedError):
        return HTTPStatus.NOT_IMPLEMENTED.value
    if isinstance(e, SAMBrokerNotReadyError):
        return HTTPStatus.SERVICE_UNAVAILABLE.value
    if isinstance(e, (SAMBrokerNotFoundError, APIV1CLIViewNotFoundError)):
        return HTTPStatus.NOT_FOUND.value
    if isinstance(e, SAMBrokerReadOnlyError):
        return HTTPStatus.METHOD_NOT_ALLOWED.value
    if (
        isinstance(
            e,
            (
                SAMBrokerPermissionError,
                SmarterAPIV1CLIViewNotAuthenticatedError,
                SmarterInvalidApiKeyError,
                SmarterTokenError,
                NotAuthenticated,
                AuthenticationFailed,
            ),
        )
        # a bare AttributeError is raised by a django admin decorator if request or request.user is None.
        # its exact type, not isinstance(): Django's RelatedObjectDoesNotExist is also an AttributeError.
        or type(e) is AttributeError  # pylint: disable=unidiomatic-typecheck
    ):
        return HTTPStatus.FORBIDDEN.value
    if client_error_in(e) is not None:
        return HTTPStatus.BAD_REQUEST.value
    if isinstance(e, SAMBrokerError) and e.__cause__ is None:
        return HTTPStatus.BAD_REQUEST.value
    return HTTPStatus.INTERNAL_SERVER_ERROR.value


def session_csrf_failure(request: Request) -> Optional[str]:
    """
    Explain why a signed-in browser session failed authentication, if it was the CSRF check.

    DRF's ``SessionAuthentication`` rejects a session request without a valid CSRF token, and then
    treats it as anonymous, so the view sees only ``NotAuthenticated``. DRF also replaces the Django
    request's user with ``AnonymousUser``, so the session itself is the evidence: if it holds a
    signed-in user's id, the user was signed in, and the CSRF check is what failed.

    :param request: The DRF request that failed authentication.
    :returns: ``CSRF cookie not set.`` when the browser sent no ``csrftoken`` cookie, e.g. because
        it expired (issue #885); ``CSRF token missing or incorrect.`` when it sent one; or None if
        the session isn't signed in, so that the failure is not about CSRF.
    """
    session = getattr(request._request, "session", None)  # pylint: disable=protected-access
    if session is None or not session.get(SESSION_KEY):
        return None
    if settings.CSRF_COOKIE_NAME not in request.COOKIES:
        return "CSRF cookie not set."
    return "CSRF token missing or incorrect."


def describe_exception(e: BaseException, status: int) -> Optional[str]:
    """
    Return the description of an error for the client, or None to use the exception's own message.

    A client error says what the client did wrong, including the validation error that caused it, if any. A 500 names
    the exception's class. The note that asks for a bug report isn't part of the description: see
    :func:`bug_report_note`.

    :param e: The exception.
    :param status: The HTTP status of the response, from :func:`http_status_for_exception`.
    :returns: The description, or None.
    """
    client_error = client_error_in(e)
    if isinstance(e, (PydanticValidationError, DjangoValidationError)):
        description = format_validation_error(e)
    elif client_error is not None and client_error is not e:
        description = f"{e}: {format_validation_error(client_error)}"
    elif client_error is not None or status == HTTPStatus.INTERNAL_SERVER_ERROR.value:
        description = str(e)
    else:
        return None
    if status == HTTPStatus.INTERNAL_SERVER_ERROR.value:
        description = f"{type(e)}: {description}"
    return description


def bug_report_note(status: int) -> Optional[str]:
    """
    Return the note that asks the client to report a bug, if the response is a 500.

    It goes to the client only, as the error response's ``client_note``, and never into the log: the log already has the
    traceback, and Grafana Alloy redacts the support email address in it as personal data (#1144).

    :param status: The HTTP status of the error response.
    :returns: :data:`BUG_REPORT` for a 500, otherwise None.
    """
    if status == HTTPStatus.INTERNAL_SERVER_ERROR.value:
        return BUG_REPORT
    return None


class CliBaseApiView(APIView, SmarterRequestMixin):
    """
    The base class of every view of the cli api, ``/api/v1/cli/<command>/``.

    It does what every command needs before its view runs:

    - It authenticates the request, by its API key (``Authorization: Token <key>``) or by its web console session.
    - It finds the :attr:`command` in the url, and the :attr:`manifest_kind` and :attr:`manifest_name` in the url, its
      query parameters or the manifest.
    - It provides the :attr:`broker` of the kind. The broker is created when the view first reads it, so a command that
      has no broker, e.g. ``whoami``, never pays for one.
    - It turns an exception that the view raises into a JSON error response: see :meth:`dispatch`.

    A view then only calls one of the broker's methods:

    .. code-block:: python

        class ApiV1CliLogsApiView(CliBaseApiView):
            def post(self, request, kind, *args, **kwargs):
                return self.broker.logs(request=request, kwargs=kwargs)
    """

    permission_classes: tuple[type[BasePermission], ...] = (SmarterAuthenticatedPermissionClass,)
    authentication_classes: tuple[type[BaseAuthentication], ...] = (SmarterTokenAuthentication, SessionAuthentication)

    def get_permissions(self):
        """
        Return the permission checks of the request: none for an OPTIONS request, or else ``permission_classes``.

        A browser sends an OPTIONS request, a CORS preflight, before a request to another origin, and never sends
        credentials with it. If the preflight had to be authenticated, it would fail, and the browser would never send
        the real request, which has credentials. The CORS middleware normally answers the preflight before it gets here,
        but not if the origin isn't allowed, or the middleware is off.

        :returns: The permission objects.
        """
        if getattr(self, "request", None) is not None and self.request.method == "OPTIONS":
            return []
        return super().get_permissions()

    _BrokerClass: Optional[Type[AbstractBroker]] = None
    _broker: Optional[AbstractBroker] = None
    _manifest_data: Optional[Union[SmarterDictType, str]] = None
    """The manifest, or the JSON text of it until :attr:`manifest_data` parses it."""
    _manifest_kind: Optional[str] = None
    _manifest_kind_url_parsed: bool = False
    _manifest_name: Optional[str] = None
    _prompt: Optional[str] = None

    def __init__(self, *args, **kwargs):
        """
        Create the view.

        Any user, account, profile or request among the arguments is given to the request mixin.

        Django creates a view without any of them, and calls :meth:`setup` with the request.

        :param args: The arguments of the view, and of
            :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin`.
        :param kwargs: The keyword arguments of the view, and optionally ``user``, ``account``, ``user_profile`` and
            ``request``.
        """
        super().__init__(*args, **kwargs)

        # extract user, account, user_profile, and request from kwargs
        # in practice it is highly unlikely that these will be passed in
        # via kwargs, since DRF begins the request lifecycle by calling
        # setup() and dispatch(), but we include them here for completeness
        # as well as to document the expected parameters.
        user = kwargs.pop("user", None) or next((arg for arg in args if isinstance(arg, User)), None)
        account = kwargs.pop("account", None) or next((arg for arg in args if isinstance(arg, Account)), None)
        user_profile = kwargs.pop("user_profile", None) or next(
            (arg for arg in args if isinstance(arg, UserProfile)), None
        )
        request = kwargs.pop("request", None) or next(
            (arg for arg in args if isinstance(arg, (Request, HttpRequest, ASGIRequest))), None
        )
        SmarterRequestMixin.__init__(
            self, request=request, user=user, account=account, user_profile=user_profile, *args, **kwargs
        )

    @property
    def formatted_class_name(self) -> str:
        """
        Return the view's class name, as log and error messages show it.

        :returns: The class name, formatted for a terminal, with the object's id.
        """
        parent_class = super().formatted_class_name
        this_class = f".{CliBaseApiView.__name__}[][{id(self)}]"
        return f"{parent_class}{self.formatted_text(this_class)}"

    @property
    def BrokerClass(self) -> Type[AbstractBroker]:
        """
        Return the broker class of the manifest's kind.

        :returns: The class.
        :raises APIV1CLIViewBadRequestError: If the request names no kind, or one that has no broker.
        """
        if not self._BrokerClass:
            if self.manifest_kind:
                self._BrokerClass = Brokers.get_broker(self.manifest_kind)
                logger.debug(
                    "set to: %s",
                    self._BrokerClass.__name__ if self._BrokerClass else "<None>",
                )
            if not self._BrokerClass:
                raise APIV1CLIViewBadRequestError(
                    f"Could not find broker for {self.manifest_kind or '<-- Missing -->'} manifest."
                )
            # a kind whose SAM app is disabled, e.g. with SMARTER_APP_GUARDRAIL_ENABLE=false, has no broker.
            if self.manifest_kind:
                raise_if_kind_disabled(self.manifest_kind)
        return self._BrokerClass

    @property
    def broker(self) -> Optional[AbstractBroker]:
        """
        Return the broker of the manifest's kind, created for this request and its user.

        The broker performs the command: it creates, reads, updates, deletes or deploys the resource. It is created
        once.

        :returns: The broker, or None if creating it failed for a reason that is not the client's fault, which is
            logged.
        :raises APIV1CLIViewBadRequestError: If the request names no kind, or one that has no broker.
        :raises Exception: One of :data:`CLIENT_ERRORS`, if the manifest is not valid.
        """
        if not self._broker:
            BrokerClass = self.BrokerClass

            try:
                self._broker = BrokerClass(
                    request=self.smarter_request,
                    user=self.user,
                    account=self.user_profile.cached_account if self.user_profile else None,
                    user_profile=self.user_profile,
                    api_version=SMARTER_API_VERSION,
                    name=self.manifest_name,
                    kind=self.manifest_kind,
                    manifest=self.manifest_data,
                )
                if self._broker:
                    logger.debug(
                        "broker %s %s is instantiated and ready.",
                        self._broker.kind,
                        self._broker.name,
                    )
                else:
                    logger.debug(
                        "broker %s %s is instantiated but is not in a ready state.",
                        self._broker.kind,
                        self._broker.name,
                    )
                return self._broker
            except APIV1CLIViewError as e:
                logger.error(
                    "failed to instantiate broker: %s",
                    e,
                    exc_info=True,
                )
            except CLIENT_ERRORS as e:
                # the manifest is not valid, e.g. a Pydantic validation error. This is the
                # client's error, which must be returned to the client rather than swallowed.
                logger.warning(
                    "the %s manifest is not valid: %s",
                    self.manifest_kind,
                    e,
                )
                raise
            # pylint: disable=broad-except
            except Exception as e:
                logger.error(
                    "unexpected error instantiating broker: %s: %s",
                    type(e),
                    e,
                    exc_info=True,
                )

        return self._broker

    @property
    def manifest_data(self) -> Optional[SmarterDictType]:
        """
        Return the manifest in the request's body.

        :returns: The manifest, as a dictionary that has not been validated, or None if the body has none.
        """
        data = self._manifest_data
        # belt & suspenders: ensure that the manifest data is a json object.
        if isinstance(data, str) and data:
            parsed: SmarterDictType = json.loads(data)
            self._manifest_data = parsed
            return parsed
        if isinstance(data, str):
            return None
        return data

    @property
    def manifest_name(self) -> Optional[str]:
        """
        Return the name of the resource that the request is about.

        It is the ``name`` of the url or of its query parameters, e.g.
        ``/api/v1/cli/describe/LLMClient/?name=my-client``, or else the manifest's ``metadata.name``.

        :returns: The name, or None if the request has none.
        """
        if not self._manifest_name and self.manifest_data:
            metadata = self.manifest_data.get("metadata")
            if isinstance(metadata, dict):
                self._manifest_name = metadata.get("name")
        return self._manifest_name

    @property
    def manifest_kind(self) -> Optional[str]:
        """
        Return the kind of resource that the request is about.

        It is the kind in the url, e.g. ``/api/v1/cli/logs/LLMClient/``, or else the manifest's ``kind``.

        :returns: The kind, or None for a command that has none, e.g. ``whoami``.
        """
        if not self._manifest_kind and self.manifest_data:
            self._manifest_kind = str(self.manifest_data.get("kind", None))

        # if we still don't have a manifest kind, then we should
        # analyze the url path to determine the manifest kind.
        # urls:
        # - http://testserver/api/v1/cli/logs/LLMClient/?name=TestLLMClient
        # - http://testserver/api/v1/cli/prompt/config/TestLLMClient/
        if not self._manifest_kind and not self._manifest_kind_url_parsed:
            url = self.url
            # from_url() raises TypeError on None, so a request without a url has no kind.
            # It logs a warning whenever the url has no kind, so it is called once per request.
            if url is not None:
                self._manifest_kind = SAMKinds.from_url(url)
                self._manifest_kind_url_parsed = True
            if self._manifest_kind:
                logger.warning(
                    "setting manifest kind to %s from analysis of url %s",
                    self._manifest_kind,
                    self.smarter_request,
                )

        # may or may not have a manifest kind at this point.
        # anti examples:
        # - http://testserver/api/v1/cli/whoami/
        # - http://testserver/api/v1/cli/apply/
        return self._manifest_kind

    @cached_property
    def command(self) -> SmarterJournalCliCommands:
        """
        Return the cli command that the url names.

        ``/api/v1/cli/apply/`` is ``SmarterJournalCliCommands.APPLY``, for example. The value is cached until
        ``smarter_request`` is set again.

        :returns: The command.
        :raises APIV1CLIViewError: If the url isn't one of the cli api's.
        """
        match = CLI_COMMAND_PATTERN.search(self.url or "")
        if match:
            _command = match.group(1)
            _command = self.to_snake_case(_command)
            return SmarterJournalCliCommands(_command)
        raise APIV1CLIViewError(f"Could not determine command from url: {self.url}")

    @property
    def cba_ready(self) -> bool:
        """
        Return whether this class is ready, for :attr:`ready`, which it always is.

        :returns: True.
        """
        return True

    @property
    def is_cli_base_api_view_ready_state(self) -> str:
        """
        Return :attr:`cba_ready` as a word, for log messages.

        :returns: The word, formatted for a terminal.
        """
        if self.cba_ready:
            return self.formatted_state_ready
        return self.formatted_state_not_ready

    @property
    def ready(self) -> bool:
        """
        Return whether the view has what it needs to handle the request.

        :returns: True if its request mixin is ready.
        """
        if not self.srm_ready:
            logger.debug("returning False because SmarterRequestMixin is not ready")
            return False
        return self.cba_ready

    def setup(self, request: HttpRequest, *args, **kwargs):
        """
        Prepare the view for a request, before it is authenticated, and send the ``api_request_initiated`` signal.

        Django calls it before :meth:`dispatch`.

        :param request: The request.
        :param args: The url's positional arguments.
        :param kwargs: The url's named arguments, e.g. ``kind``.
        """
        super().setup(request, *args, **kwargs)
        SmarterRequestMixin.smarter_request_setup(self, request=request, *args, **kwargs)

        # note: setup() is the earliest point in the request lifecycle where we can
        # send signals.
        api_request_initiated.send(sender=self.__class__, instance=self, request=request)

    def initial(self, request: Request, *args, **kwargs):
        """
        Authenticate the request, and read the kind, the name and the manifest from it.

        Django REST Framework calls it from :meth:`dispatch`, before the view's ``post()`` or ``get()``. The user is
        known only once the framework has authenticated the request, so the request mixin is given the request again
        afterwards, if it doesn't have its user yet.

        :param request: The request, as Django REST Framework wraps it.
        :param args: The url's positional arguments.
        :param kwargs: The url's named arguments, e.g. ``kind``.
        :raises SmarterAPIV1CLIViewNotAuthenticatedError: If the request is not authenticated, unless it is an internal
            one.
        :raises SmarterConfigurationError: If the request can't be given to the request mixin.
        :raises SAMBadRequestError: If the url names a kind that has no broker.
        """
        # there are cases where the requests lifecycle begins with a ASGIRequest that is
        # eventually wrapped into a DRF Request object. So we need to ensure that
        # the smarter_request is always set to the DRF Request object.
        try:
            self.smarter_request = request
        except Exception as e:
            logger.error(
                "error setting smarter_request: %s: %s",
                type(e),
                e,
                exc_info=True,
            )
            raise SmarterConfigurationError(
                f"{self.formatted_class_name} error during initialization: could not set request object."
            ) from e

        # Check if the request is authenticated. If not, raise an
        # authentication error. see SmarterTokenAuthentication for details
        # on how the token is validated.
        # The token is passed in the Authorization header as a Bearer token
        # of the form: 'Authorization: Token YOUR-64-CHARACTER-SMARTER-API-KEY'
        try:
            super().initial(request, *args, **kwargs)

            # super().initial() just ran DRF's real authentication pipeline
            # (SmarterTokenAuthentication and/or SessionAuthentication), which
            # is the only path that resolves session-based auth. The earlier
            # `self.smarter_request = request` assignment above ran before
            # that, when `request.user` was still anonymous, so it could only
            # pick up token-based auth via self.authenticate() (see its
            # docstring: it only ever tries self.api_token). Re-assign now so
            # SmarterRequestMixin/AccountMixin (self.user, self.user_profile,
            # self.account) reflect the now-authenticated request.user,
            # rather than staying stuck on the pre-auth Anonymous state for
            # session-authenticated requests. When the mixin already has the
            # request's user, e.g. from token auth, nothing would change, and
            # re-assigning would only rebuild every cached property.
            if self.user is None or self.user != request.user:
                self.smarter_request = request
        except NotAuthenticated as e:
            self._handle_not_authenticated(request, e)
        except Exception as e:
            logger.error(
                "unexpected error during authentication: %s: %s",
                type(e),
                e,
                exc_info=True,
            )
            raise SmarterAPIV1CLIViewNotAuthenticatedError(
                "Smarter api v1 command-line interface error: authentication failed due to an unexpected error"
            ) from e

        if self.smarter_request is None:
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}.smarter_request request object is not set. This should not happen."
            )
        self._initialize_manifest_context(kwargs)

    def _handle_not_authenticated(self, request: Request, e: NotAuthenticated) -> None:
        """
        Log a failed authentication, and raise unless the request is an internal api request.

        :param request: The DRF request that failed authentication.
        :param e: The authentication error that DRF raised.
        :raises SmarterAPIV1CLIViewNotAuthenticatedError: If the request is not an internal api request. The
            message says whether the session failed the CSRF check, the Authorization header is invalid, or the
            request has no Authorization header.
        """
        logger.warning(
            "authentication failed for url: %s, user: %s, self.user: %s is_authenticated: %s",
            request,
            request.user,
            self.user_profile,
            is_authenticated_request(request),
        )
        if self.is_internal_api_request(request):
            logger.debug(
                "internal api request. Skipping authentication: %s",
                request,
            )
            return

        # regardless of the authentication error, we still need to
        # initialize the SmarterRequestMixin so that we can
        # access the request object, headers, url, etc.
        auth_header = request.headers.get("Authorization")
        csrf_failure = session_csrf_failure(request)
        if not auth_header and csrf_failure:
            # a signed-in browser session, e.g. a web console React app, that failed only
            # the CSRF check: say so, rather than blame a missing api key.
            logger.warning(
                "the session is signed in, but the request failed the CSRF check: %s",
                csrf_failure,
            )
            raise SmarterAPIV1CLIViewNotAuthenticatedError(
                f"Smarter api v1 command-line interface error: {csrf_failure} Reload the page and try again."
            ) from e
        # a rejected request is the client's error, answered with 403: a WARNING,
        # and the guidance for the client goes in the response, not the log.
        if auth_header:
            logger.warning(
                "Authorization header '%s' seems to be invalid. The following exception was raised: %s",
                mask_string(auth_header),
                e,
            )
            raise SmarterAPIV1CLIViewNotAuthenticatedError(
                "Smarter api v1 command-line interface error: authentication failed"
            ) from e
        logger.warning(
            "the request has no Authorization header: %s",
            e,
        )
        raise SmarterAPIV1CLIViewNotAuthenticatedError(
            "Smarter api v1 command-line interface error: authentication failed. The request has no "
            "Authorization header. Add one of the form 'Authorization: Token <your Smarter API key>'."
        ) from e

    def _initialize_manifest_context(self, kwargs: dict) -> None:
        """
        Set the prompt or manifest data, the manifest's name and the manifest's kind from the request.

        :param kwargs: The view's keyword arguments, the url parameters that the router extracted.
        :raises SAMBadRequestError: If the url names a kind that has no broker.
        """
        # Manifest parsing and broker instantiation are lazy implementations.
        # So for now, we'll only set the private class variable _manifest_data
        # from the request body, and then we'll leave it to the child views to
        # decide if/when to actually parse the manifest and instantiate the broker.

        # if the command is 'prompt', then the raw prompt text
        # or the encoded file attachment data will be in the request body.
        # otherwise, the request body should contain manifest text.
        if self.command == SmarterJournalCliCommands.PROMPT:
            self._prompt = self.data if isinstance(self.data, str) else None
            self._manifest_kind = SAMKinds.PROMPT.value
        else:
            self._manifest_data = self.data if isinstance(self.data, dict) else None

        # Parse the query string parameters from the request into a dictionary.
        # This is used to pass additional parameters to the child view's post method.
        self._manifest_name = self.params.get("name", None) if self.params else kwargs.get("name", None)

        # DRF ignores what initial() returns, so an unsupported kind is raised, and dispatch()
        # answers it with a 400. The url's kind is unsupported, so there is none to find in it.
        kind = kwargs.get("kind", None)
        if kind:
            self._manifest_kind = Brokers.get_broker_kind(kind)
            if not self._manifest_kind:
                self._manifest_kind_url_parsed = True
                raise SAMBadRequestError(f"Unsupported manifest kind: {kind}. should be one of {SAMKinds.all()}")
            raise_if_kind_disabled(self._manifest_kind)

    # pylint: disable=too-many-return-statements,too-many-branches
    def dispatch(self, request: HttpRequest, *args, **kwargs):
        """
        Handle the request, and answer an exception that the view raises with a JSON error response.

        It sends the ``api_request_completed`` signal after a success, and ``api_request_failed`` after an exception.
        The receiver of the second logs the failure. The error response is journaled, and its status and description
        come from :func:`http_status_for_exception` and :func:`describe_exception`. A request that the platform makes to
        itself skips the CSRF check.

        :param request: The Django request.
        :param args: The url's positional arguments.
        :param kwargs: The url's named arguments, e.g. ``kind``.
        :returns: The view's response, or the error response.
        """
        if self.is_internal_api_request(request):
            setattr(request, "_dont_enforce_csrf_checks", True)

        # setup() has usually set this same request already. Setting it again would only
        # rebuild every cached property.
        if self.smarter_request is not request:
            self.smarter_request = request
        response = None
        try:
            response = super().dispatch(request, *args, **kwargs)
            api_request_completed.send(sender=self.__class__, instance=self, request=request, response=response)
            return response
        # pylint: disable=broad-except
        except Exception as e:
            status = http_status_for_exception(e)
            description = describe_exception(e, status)
            # its receiver logs the failure, with the traceback of a 500: it runs inside this except block.
            api_request_failed.send(
                sender=self.__class__,
                instance=self,
                request=request,
                response=response,
                exception=e,
                status=status,
                description=description,
            )

            return SmarterJournaledJsonErrorResponse(
                request=request,
                thing=self.manifest_kind,
                command=self.command,
                e=e,
                status=status,
                stack_trace=traceback.format_exc(),
                description=description,
                client_note=bug_report_note(status),
            )
