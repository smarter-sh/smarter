"""
The base classes of the REST api's authenticated views: who may call a view, and on behalf of which account.

A view of the REST api, under ``/api/v1/``, needs three things before it can handle a request: the caller must be
authenticated, the caller's user profile and account must be known, and, for the administrative views, the caller must
be a superuser. A view that subclasses one of the classes in this module has all three, and contains only its own
logic.

**What it provides**

- :class:`SmarterAuthenticatedAPIView` and :class:`SmarterAuthenticatedListAPIView`: the base classes of views that
  any authenticated user may call.
- :class:`SmarterAdminAPIView` and :class:`SmarterAdminListAPIView`: the base classes of views that only superusers
  may call. Both take their checks from :class:`SmarterAdminAPIMixin`.

**How it works**

Each class combines a Django REST framework (DRF) view with
:class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin`, which resolves the request's user, user
profile and account. For example, a client sends ``GET /api/v1/accounts/`` with an api key in the ``Authorization``
header:

1. Django calls ``setup()``, which gives the request to the mixin, and sends the ``api_request_initiated`` signal.
2. DRF authenticates the request, with
   :class:`~smarter.apps.core.platform.api.token_authentication.SmarterTokenAuthentication` for an api key, or with
   DRF's ``SessionAuthentication`` for a browser's session, and applies the view's permissions.
3. ``initial()`` runs. A superuser view checks the user here, after DRF has authenticated the request, so that the
   owner of an api key is recognized. The response for anyone else is ``403``.
4. The view's own method, such as ``get()``, handles the request. It reads ``self.user_profile``.
5. A superuser view sends the ``api_request_completed`` signal from ``finalize_response()``.

**Signals**

:mod:`smarter.apps.core.platform.receivers` logs both signals. :class:`SmarterAuthenticatedAPIView` sends only
``api_request_initiated``, and :class:`SmarterAuthenticatedListAPIView` sends neither.

The permission classes, and the base classes of the public views, are in
:mod:`smarter.apps.core.platform.api.helpers`.
"""

from functools import cached_property
from typing import Union

from django.http import HttpRequest, HttpResponseBase, HttpResponseForbidden
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import ListAPIView
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from smarter.apps.core.account.mixins.request import SmarterRequestMixin
from smarter.apps.core.platform.api.helpers import SmarterAuthenticatedPermissionClass
from smarter.apps.core.platform.api.token_authentication import (
    SmarterTokenAuthentication,
)
from smarter.apps.core.platform.signals import (
    api_request_completed,
    api_request_initiated,
)
from smarter.common.utils import is_authenticated_request
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.API_LOGGING])


# ------------------------------------------------------------------------------
# API Authenticated Views
# ------------------------------------------------------------------------------


class SmarterAuthenticatedAPIView(APIView, SmarterRequestMixin):
    """
    The base class of REST api views that require an authenticated user, but no particular role.

    Subclass it for a view of a single object or operation, such as
    :class:`~smarter.apps.core.account.api.v1.views.usage.TokenUsageView`, and implement ``get()``, ``post()`` and so
    on as in any DRF view. Inside them, ``self.user_profile`` and ``self.account`` identify the caller. An
    unauthenticated request is refused before the view's method runs, unless it is an ``OPTIONS`` request.

    **What it adds to DRF's APIView**

    - **Authentication** by a Smarter api key or by a Django session, whichever the request carries.
    - **SmarterRequestMixin**, which resolves the request's user, user profile and account. :meth:`setup` gives it
      Django's request, and :meth:`initial` replaces that with DRF's authenticated request if the mixin isn't ready
      yet.
    - **The api_request_initiated signal**, which :meth:`setup` sends.
    """

    permission_classes = [SmarterAuthenticatedPermissionClass]
    authentication_classes = [SmarterTokenAuthentication, SessionAuthentication]

    def get_permissions(self):
        """
        Return the view's permissions, or none for an ``OPTIONS`` request.

        ``OPTIONS`` requests, such as a CORS preflight or a DRF metadata request, never carry credentials, so they
        don't require authentication.

        :returns: The permission instances, or an empty list for an ``OPTIONS`` request.
        """
        if getattr(self, "request", None) is not None and self.request.method == "OPTIONS":
            return []
        return super().get_permissions()

    def __init__(self, *args, **kwargs):
        """
        Initialize the view, and its SmarterRequestMixin.

        :param args: Passed to the view and to SmarterRequestMixin.
        :param kwargs: Passed to the view. ``request``, ``user``, ``account`` and ``user_profile``
            are passed to SmarterRequestMixin.
        """
        super().__init__(*args, **kwargs)
        self.request = kwargs.pop("request", None)
        user = kwargs.pop("user", None)
        account = kwargs.pop("account", None)
        user_profile = kwargs.pop("user_profile", None)
        SmarterRequestMixin.__init__(
            self, request=self.request, user=user, account=account, user_profile=user_profile, *args, **kwargs
        )

    @cached_property
    def formatted_class_name(self):
        """The view's dotted class name, formatted for log messages."""
        class_name = f"{__name__}.{SmarterAuthenticatedAPIView.__name__}"
        return self.formatted_text(class_name)

    def setup(self, request: HttpRequest, *args, **kwargs):
        """
        Set up the view for the request, and send the ``api_request_initiated`` signal.

        Django calls this before ``dispatch()``.

        :param request: The incoming HTTP request.
        :param args: Passed to DRF's ``setup()``.
        :param kwargs: Passed to DRF's ``setup()``.
        """
        # drf setup logic
        super().setup(request, *args, **kwargs)

        # go through our own request and account mixin setup logic
        self.smarter_request = request

        # overwrite the request object with our smarter_request object
        if not self.smarter_request:
            logger.warning(
                "smarter_request is None after setting it to request: %s",
                request,
            )
        # DRF's stubs declare APIView.request a Request, which dispatch() makes it. Until then, as
        # Django's View.setup() does, it is the HttpRequest.
        self.request = self.smarter_request  # type: ignore[assignment]
        api_request_initiated.send(sender=self.__class__, instance=self, request=request)

    def initial(self, request: Request, *args, **kwargs):
        """
        Complete the initialization of SmarterRequestMixin with DRF's request, then run DRF's ``initial()``.

        This is the earliest point in the lifecycle of a DRF view at which DRF's own request exists. Until then,
        SmarterRequestMixin and AccountMixin are only partially initialized, because the user of an api key isn't
        known.

        :param request: DRF's request.
        :param args: Passed to DRF's ``initial()``.
        :param kwargs: Passed to DRF's ``initial()``.
        """
        if not self.srm_ready and self.smarter_request is not request:
            self.smarter_request = request
        super().initial(self.request, *args, **kwargs)


class SmarterAuthenticatedListAPIView(ListAPIView, SmarterRequestMixin):
    """
    The base class of REST api list views that require an authenticated user, but no particular role.

    It is the counterpart of :class:`SmarterAuthenticatedAPIView` for views that return a list of objects. A subclass
    implements DRF's ``get_queryset()``, which must limit the rows to those that ``self.user_profile`` may read: this
    class checks only that the caller is authenticated.

    **What it adds to DRF's ListAPIView**

    - **Authentication** by a Smarter api key or by a Django session, whichever the request carries.
    - **SmarterRequestMixin**, which resolves the request's user, user profile and account. :meth:`initial` gives it
      DRF's authenticated request.

    It sends neither of the api's request signals.
    """

    permission_classes = [SmarterAuthenticatedPermissionClass]
    authentication_classes = [SmarterTokenAuthentication, SessionAuthentication]

    def get_permissions(self):
        """
        Return the view's permissions, or none for an ``OPTIONS`` request.

        ``OPTIONS`` requests, such as a CORS preflight or a DRF metadata request, never carry credentials, so they
        don't require authentication.

        :returns: The permission instances, or an empty list for an ``OPTIONS`` request.
        """
        if getattr(self, "request", None) is not None and self.request.method == "OPTIONS":
            return []
        return super().get_permissions()

    def __init__(self, *args, **kwargs):
        """
        Initialize the view, and its SmarterRequestMixin.

        DRF/Django's ``View.__init__()`` does not call ``super().__init__()``, so without this,
        ``SmarterRequestMixin.__init__()`` (and thus ``self._srm_ready`` and friends) would never
        be invoked, causing an AttributeError the first time ``self.srm_ready`` is accessed.

        :param args: Passed to the view and to SmarterRequestMixin.
        :param kwargs: Passed to the view. ``request``, ``user``, ``account`` and ``user_profile``
            are passed to SmarterRequestMixin.
        """
        super().__init__(*args, **kwargs)
        self.request = kwargs.pop("request", None)
        user = kwargs.pop("user", None)
        account = kwargs.pop("account", None)
        user_profile = kwargs.pop("user_profile", None)
        SmarterRequestMixin.__init__(
            self, request=self.request, user=user, account=account, user_profile=user_profile, *args, **kwargs
        )

    @cached_property
    def formatted_class_name(self):
        """The view's dotted class name, formatted for log messages."""
        class_name = f"{__name__}.{SmarterAuthenticatedListAPIView.__name__}"
        return self.formatted_text(class_name)

    def initial(self, request: Request, *args, **kwargs):
        """
        Give DRF's request to SmarterRequestMixin, then run DRF's ``initial()``.

        :param request: DRF's request.
        :param args: Passed to DRF's ``initial()``.
        :param kwargs: Passed to DRF's ``initial()``.
        """
        # setting the same request again would only rebuild every cached property.
        if self.smarter_request is not request:
            self.smarter_request = request
        super().initial(self.request, *args, **kwargs)


# ------------------------------------------------------------------------------
# Admin API Views
# ------------------------------------------------------------------------------
class SmarterAdminAPIMixin(SmarterRequestMixin):
    """
    The role checks of the REST api's administrative views: whether the caller is a superuser, or staff.

    :class:`SmarterAdminAPIView` and :class:`SmarterAdminListAPIView` mix it in, and call :meth:`check_superuser` from
    their ``initial()``, which refuses the request of anyone who isn't a superuser. :meth:`is_superuser` and
    :meth:`is_staff` only report the role, for a view that adapts its response to it.

    The checks read the user from the request's user profile. A user who has no profile therefore fails every check,
    even a superuser.
    """

    request: Request

    def is_superuser(self) -> bool:
        """
        Return whether the request is authenticated, and its user is a superuser.

        :returns: True if the user is a superuser, False otherwise.
        """
        if not is_authenticated_request(self.request):
            logger.warning(
                "request user is not authenticated: %s",
                self.request.user,
            )
            return False
        if not self.user_profile:
            return False
        if not self.user_profile.user.is_superuser:
            return False
        return True

    def check_superuser(self) -> None:
        """
        Refuse the request unless the authenticated user is a superuser.

        :raises PermissionDenied: If the user isn't a superuser. DRF turns the exception into a ``403`` response.
        """
        if not self.is_superuser():
            raise PermissionDenied(f"User {self.user_profile} does not have superuser privileges.")

    def is_staff(self) -> bool:
        """
        Return whether the request is authenticated, and its user is staff or a superuser.

        :returns: True if the user is staff or a superuser, False otherwise.
        """
        if not is_authenticated_request(self.request):
            logger.warning(
                "request user is not authenticated: %s",
                self.request.user,
            )
            return False
        if not self.user_profile:
            return False
        user = self.user_profile.user
        if not user.is_staff and not user.is_superuser:
            return False
        return True


class SmarterAdminAPIView(APIView, SmarterAdminAPIMixin):
    """
    The base class of REST api views that only superusers may use.

    Most of the REST api's views of a single resource derive from it, such as
    :class:`~smarter.apps.core.account.api.v1.views.account.AccountView` and
    :class:`~smarter.apps.core.secret.api.v1.views.SecretView`. A subclass implements ``get()``, ``post()`` and so on,
    and needn't check the caller's role: the request of anyone but a superuser is refused with ``403`` before they
    run.

    **What it adds to DRF's APIView**

    - **Authentication** by a Smarter api key or by a Django session, whichever the request carries.
    - **SmarterRequestMixin**, which :meth:`setup` initializes with the request, and which resolves the request's
      user, user profile and account.
    - **The superuser check**, in :meth:`initial`.
    - **The api_request_initiated and api_request_completed signals**, which :meth:`setup` and
      :meth:`finalize_response` send, once per request.
    """

    permission_classes = [SmarterAuthenticatedPermissionClass]
    authentication_classes = [SmarterTokenAuthentication, SessionAuthentication]

    @cached_property
    def formatted_class_name(self):
        """The view's dotted class name, formatted for log messages."""
        class_name = f"{__name__}.{SmarterAdminAPIView.__name__}"
        return self.formatted_text(class_name)

    def __init__(self, *args, **kwargs):
        """
        Initialize the view, and its SmarterRequestMixin.

        :param args: Passed to the view and to SmarterRequestMixin.
        :param kwargs: Passed to the view. ``request``, ``user``, ``account`` and ``user_profile``
            are passed to SmarterRequestMixin.
        """
        super().__init__(*args, **kwargs)
        request = kwargs.pop("request", None)
        user = kwargs.pop("user", None)
        account = kwargs.pop("account", None)
        user_profile = kwargs.pop("user_profile", None)
        SmarterRequestMixin.__init__(
            self, request=request, user=user, account=account, user_profile=user_profile, *args, **kwargs
        )

    def setup(self, request: HttpRequest, *args, **kwargs) -> None:
        """
        Set up the view and its SmarterRequestMixin, and send the ``api_request_initiated`` signal.

        Django calls this before ``dispatch()``.

        :param request: The incoming HTTP request.
        :param args: Passed to DRF's ``setup()`` and to SmarterRequestMixin.
        :param kwargs: Passed to DRF's ``setup()``. ``user``, ``account`` and ``user_profile`` are
            passed to SmarterRequestMixin.
        """
        user = kwargs.pop("user", None)
        account = kwargs.pop("account", None)
        user_profile = kwargs.pop("user_profile", None)
        super().setup(request, *args, **kwargs)
        SmarterRequestMixin.__init__(
            self, request=request, user=user, account=account, user_profile=user_profile, *args, **kwargs
        )

        # note: setup() is the earliest point in the request lifecycle where we can
        # send signals.
        api_request_initiated.send(sender=self.__class__, instance=self, request=request)

    def initial(self, request: Request, *args, **kwargs):
        """
        Run DRF's ``initial()``, then refuse the request unless its user is a superuser.

        The check runs here, after DRF has authenticated the request, so that the owner of an api key is recognized as
        well as the user of a session.

        :param request: DRF's request.
        :param args: Passed to DRF's ``initial()``.
        :param kwargs: Passed to DRF's ``initial()``.
        :raises PermissionDenied: If the authenticated user isn't a superuser.
        """
        super().initial(request, *args, **kwargs)
        self.check_superuser()

    def dispatch(
        self, request: HttpRequest, *args, **kwargs
    ) -> Union[HttpResponseBase, HttpResponseForbidden, Response]:
        """
        Dispatch the request as DRF does, and convert an ``AttributeError`` into a ``403`` response.

        A decorator elsewhere in the stack raises an ``AttributeError`` for a request that has no user. Any other
        ``AttributeError`` that DRF doesn't handle has the same result, and isn't logged here.

        DRF's ``dispatch()`` calls :meth:`finalize_response`, which sends the ``api_request_completed`` signal, so the
        signal is sent once per request.

        :param request: Django's request.
        :param args: Passed to DRF's ``dispatch()``.
        :param kwargs: Passed to DRF's ``dispatch()``.
        :returns: The view's response, or a ``403`` response.
        """
        try:
            return super().dispatch(request, *args, **kwargs)
        # pylint: disable=broad-except
        except AttributeError:
            # catches an error raised by a decorator elsewhere in the stack that
            # barfs when the user object is None
            # File "/home/smarter_user/venv/lib/python3.12/site-packages/django/contrib/admin/views/decorators.py", line 13, in <lambda>
            return HttpResponseForbidden("Forbidden: Invalid or missing authentication credentials.")

    def finalize_response(self, request: Request, response: Response, *args, **kwargs) -> Response:
        """
        Send the ``api_request_completed`` signal, then finalize the response as DRF does.

        :param request: The incoming HTTP request.
        :param response: The outgoing HTTP response.
        :param args: Passed to DRF's ``finalize_response()``.
        :param kwargs: Passed to DRF's ``finalize_response()``.
        :returns: The finalized response.
        """
        api_request_completed.send(sender=self.__class__, instance=self, request=request, response=response)
        return super().finalize_response(request, response, *args, **kwargs)


class SmarterAdminListAPIView(ListAPIView, SmarterAdminAPIMixin):
    """
    The base class of REST api list views that only superusers may use.

    It is the counterpart of :class:`SmarterAdminAPIView` for views that return a list, such as
    :class:`~smarter.apps.core.account.api.v1.views.account.AccountListView`. A subclass implements DRF's
    ``get_queryset()``. The request of anyone but a superuser is refused with ``403`` before the queryset is read.

    **What it adds to DRF's ListAPIView**

    - **Authentication** by a Smarter api key or by a Django session, whichever the request carries.
    - **SmarterRequestMixin**, which :meth:`setup` initializes with the request, and which resolves the request's
      user, user profile and account.
    - **The superuser check**, in :meth:`initial`.
    - **The api_request_initiated and api_request_completed signals**, which :meth:`setup` and
      :meth:`finalize_response` send, once per request.
    """

    permission_classes = [SmarterAuthenticatedPermissionClass]
    authentication_classes = [SmarterTokenAuthentication, SessionAuthentication]

    def __init__(self, *args, **kwargs):
        """
        Initialize the view, and its SmarterRequestMixin.

        :param args: Passed to the view and to SmarterRequestMixin.
        :param kwargs: Passed to the view. ``request``, ``user``, ``account`` and ``user_profile``
            are passed to SmarterRequestMixin.
        """
        super().__init__(*args, **kwargs)
        request = kwargs.pop("request", None)
        user = kwargs.pop("user", None)
        account = kwargs.pop("account", None)
        user_profile = kwargs.pop("user_profile", None)
        SmarterRequestMixin.__init__(
            self, request=request, user=user, account=account, user_profile=user_profile, *args, **kwargs
        )

    @cached_property
    def formatted_class_name(self):
        """The view's dotted class name, formatted for log messages."""
        class_name = f"{__name__}.{SmarterAdminListAPIView.__name__}"
        return self.formatted_text(class_name)

    def setup(self, request: HttpRequest, *args, **kwargs):
        """
        Set up the view and its SmarterRequestMixin, and send the ``api_request_initiated`` signal.

        Django calls this before ``dispatch()``.

        :param request: The incoming HTTP request.
        :param args: Passed to DRF's ``setup()`` and to SmarterRequestMixin.
        :param kwargs: Passed to DRF's ``setup()`` and to SmarterRequestMixin.
        """
        super().setup(request, *args, **kwargs)
        user = kwargs.pop("user", None)
        account = kwargs.pop("account", None)
        user_profile = kwargs.pop("user_profile", None)
        SmarterRequestMixin.__init__(
            self, request=request, user=user, account=account, user_profile=user_profile, *args, **kwargs
        )
        # note: setup() is the earliest point in the request lifecycle where we can
        # send signals.
        api_request_initiated.send(sender=self.__class__, instance=self, request=request)

    def initial(self, request: Request, *args, **kwargs):
        """
        Run DRF's ``initial()``, then refuse the request unless its user is a superuser.

        The check runs here, after DRF has authenticated the request, so that the owner of an api key is recognized as
        well as the user of a session.

        :param request: DRF's request.
        :param args: Passed to DRF's ``initial()``.
        :param kwargs: Passed to DRF's ``initial()``.
        :raises PermissionDenied: If the authenticated user isn't a superuser.
        """
        super().initial(request, *args, **kwargs)
        self.check_superuser()

    def dispatch(self, request: HttpRequest, *args, **kwargs):
        """
        Dispatch the request as DRF does, and convert an ``AttributeError`` into a ``403`` response.

        A decorator elsewhere in the stack raises an ``AttributeError`` for a request that has no user. The exception
        is logged at ERROR, with its traceback.

        :param request: Django's request.
        :param args: Passed to DRF's ``dispatch()``.
        :param kwargs: Passed to DRF's ``dispatch()``.
        :returns: The view's response, or a ``403`` response.
        """
        try:
            response = super().dispatch(request, *args, **kwargs)
        except AttributeError as e:
            logger.error(
                "encountered AttributeError: %s.",
                str(e),
                exc_info=True,
            )
            # catches an error raised by a decorator elsewhere in the stack that
            # barfs when the user object is None
            # File "/home/smarter_user/venv/lib/python3.12/site-packages/django/contrib/admin/views/decorators.py", line 13, in <lambda>
            return HttpResponseForbidden("Forbidden: Invalid or missing authentication credentials.")
        return response

    def finalize_response(self, request: Request, response: Response, *args, **kwargs):
        """
        Send the ``api_request_completed`` signal, then finalize the response as DRF does.

        :param request: The incoming HTTP request.
        :param response: The outgoing HTTP response.
        :param args: Passed to DRF's ``finalize_response()``.
        :param kwargs: Passed to DRF's ``finalize_response()``.
        :returns: The finalized response.
        """
        api_request_completed.send(sender=self.__class__, instance=self, request=request, response=response)
        return super().finalize_response(request, response, *args, **kwargs)
