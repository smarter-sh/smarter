"""
The permissions of the API's endpoints, and the base classes of the endpoints that are open to everyone.

Most of Smarter's API needs a signed-in user or an API key. Some of it is only for the people who operate the platform,
such as the journal of every account's requests. A few endpoints are for anyone, such as the drawing of the day on the
sign-in page. A view declares which of the three it is with one of these classes.

**What it provides**

- :class:`SmarterAuthenticatedPermissionClass` is for a view that needs a user.
- :class:`SmarterSuperuserPermissionClass` is for a view that needs a superuser.
- :class:`UnauthenticatedPermissionClass` is for a public view, which normally gets it by extending
  :class:`SmarterUnauthenticatedAPIView` or :class:`SmarterUnauthenticatedAPIListView`.

A view that names no permission class requires a user as well: that is the default in the project's DRF settings.

**Where the rest is**

- The base classes of the views that need a user are in
  :mod:`smarter.apps.core.account.api.token_authentication_helpers`.
- Whether a user may read or change one particular resource is decided in :mod:`smarter.apps.core.account`, not by these
  classes.
"""

from rest_framework.generics import ListAPIView
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.request import Request
from rest_framework.views import APIView


# ------------------------------------------------------------------------------
# API public views
# ------------------------------------------------------------------------------
class UnauthenticatedPermissionClass(BasePermission):
    """
    Permits every request, with or without a user: the permission of a public endpoint.

    The project's default is that an endpoint needs a user, so a public one has to say so. Naming this class in a view's
    ``permission_classes`` is a deliberate decision that is easy to find in the code.
    :class:`SmarterUnauthenticatedAPIView` and :class:`SmarterUnauthenticatedAPIListView` do it for their subclasses.

    The class decides only permission. DRF authenticates the request first, so a request with an invalid API key is
    still refused, and the rate limits still apply.
    """

    # pylint: disable=unused-argument
    def has_permission(self, request: Request, view: APIView) -> bool:
        """
        Allow every request.

        :param request: The request.
        :param view: The view.
        :returns: Always True.
        """
        return True


class SmarterAuthenticatedPermissionClass(IsAuthenticated):
    """
    Permits a request that has a user, whichever way the user was authenticated.

    It is the usual permission of a Smarter endpoint. The views of the CLI's commands and of the App Builder use it, and
    so do the base views in :mod:`smarter.apps.core.account.api.token_authentication_helpers`, which many views of the
    REST API extend. The user may come from an API key or from a web console session: that is up to the view's
    ``authentication_classes``.

    The class adds nothing to DRF's ``IsAuthenticated``. It gives Smarter's views one name for the rule. What the user
    may do with a particular resource is for the view, or the resource's broker, to check.
    """


class SmarterSuperuserPermissionClass(IsAuthenticated):
    """
    Permits a request only if its user is a superuser, someone who operates the whole platform.

    Some data belongs to no single account. The REST API of the Smarter Journal, for example, returns the requests of
    every account, so only a superuser may call it. The administrator of an account isn't necessarily a superuser.

    A request without a user is asked to authenticate. An authenticated user who isn't a superuser receives a
    ``403 Forbidden``. The user may be authenticated by an API key or by a session.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        """
        Allow a request whose authenticated user is a superuser.

        :param request: The request.
        :param view: The view.
        :returns: True if the request's user is authenticated and a superuser.
        """
        if not super().has_permission(request, view):
            return False
        # DRF types request.user loosely; an authenticated user is a User or a subclass, which has is_superuser.
        is_superuser = getattr(request.user, "is_superuser", False)
        return bool(is_superuser)


class SmarterUnauthenticatedAPIView(APIView):
    """
    The base class of a public API endpoint, which answers anyone.

    The drawing of the day on the sign-in page and the course catalogue of the Stackademy demonstration are read by
    people who have no account. Their views extend this class, and otherwise work like any DRF ``APIView``.

    A subclass may still authenticate its caller in its own way. The Stackademy enrollment views do, with
    ``authentication_classes`` of their own. The rate limit for anonymous callers applies, unless the view replaces it.
    """

    permission_classes = [UnauthenticatedPermissionClass]


class SmarterUnauthenticatedAPIListView(ListAPIView):
    """
    The base class of a public API endpoint that lists the rows of a model, which answers anyone.

    It is :class:`SmarterUnauthenticatedAPIView` for a list: a DRF ``ListAPIView`` without a permission check. A
    subclass sets a ``queryset`` and a ``serializer_class``, as for any ``ListAPIView``. Everything in the queryset
    becomes public, so it must contain only rows that anyone on the internet may read.
    """

    permission_classes = [UnauthenticatedPermissionClass]
