"""
The Stackademy course catalogue, ``/api/v1/demos/stackademy/course-catalogue/``.

Stackademy, https://github.com/smarter-sh/stackademy, is a fictional online code academy. Its course catalogue is the
remote api that the Stackademy ApiPlugin queries, so that the Stackademy LLMClients work on every platform without an
external service.
"""

import functools
import hmac
import os
from typing import Optional

from django.contrib.auth.models import AnonymousUser
from rest_framework import status
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response

from smarter.apps.backoffice.connection.models import ApiConnection
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.platform.api.helpers import SmarterUnauthenticatedAPIView
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib import json, logging
from smarter.lib.typing import SmarterDictType

from ..const import STACKADEMY_API_CONNECTION_NAME

logger = logging.getSmarterLogger(__name__)

STACKADEMY_COURSES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stackademy_courses.json")
"""The JSON file of the course catalogue, beside this module."""


@functools.cache
def load_courses(path: str) -> list[SmarterDictType]:
    """
    Read the course catalogue from its file.

    The file is part of the image, so it is read once per process, not on each request. A file
    that is not valid JSON raises, and an exception is never cached. Callers must not change the
    list or the courses that it returns.

    :param path: The catalogue's file, :data:`STACKADEMY_COURSES`.
    :returns: The courses.
    :raises SmarterConfigurationError: If the file is not valid JSON.
    """
    with open(path, encoding="utf-8") as file:
        try:
            courses = json.load(file)
        except json.JSONDecodeError as e:
            raise SmarterConfigurationError(
                "Failed to decode JSON from stackademy_courses.json. Please ensure the file is correctly formatted."
            ) from e
    return courses


def stackademy_password() -> Optional[str]:
    """
    Return the password of the Stackademy course catalogue.

    It is the value of the ``apiKey`` Secret of the Smarter account's ApiConnection named
    :data:`STACKADEMY_API_CONNECTION_NAME`, which the Stackademy ApiPlugin uses.

    :returns: The Secret's value, or ``None`` if the connection or its ``apiKey`` does not exist.
    """
    # not cached: a lookup before load_from_github creates the connection must not be remembered.
    connection = (
        ApiConnection.objects.filter(
            name=STACKADEMY_API_CONNECTION_NAME, user_profile__account=smarter_cached_objects.smarter_account
        )
        .select_related("api_key")
        .first()
    )
    if not connection or not connection.api_key:
        logger.error(
            "the Smarter account has no ApiConnection %s with an apiKey. "
            "Run manage.py load_from_github --url https://github.com/smarter-sh/stackademy --account_number %s.",
            STACKADEMY_API_CONNECTION_NAME,
            smarter_cached_objects.smarter_account.account_number,
        )
        return None
    return connection.api_key.get_secret(update_last_accessed=False)


class StackademyBearerAuthentication(BaseAuthentication):
    """
    Authenticate a request whose bearer token is the Stackademy password.

    The request is anonymous: the token identifies no user, it only proves that the caller
    knows the password, e.g. ``Authorization: Bearer <password>``.
    """

    keyword = "Bearer"
    """The scheme of the ``Authorization`` header, which is matched in any case."""

    def authenticate(self, request):
        """
        Authenticate the request's bearer token.

        :param request: The request.
        :returns: ``(AnonymousUser, token)``, or ``None`` if the request has no bearer token.
        :raises AuthenticationFailed: If the token is malformed, or is not the password.
        """
        auth = get_authorization_header(request).split()
        if not auth or auth[0].lower() != self.keyword.lower().encode():
            return None
        if len(auth) != 2:
            raise AuthenticationFailed("Invalid bearer token header.")
        try:
            token = auth[1].decode()
        except UnicodeError as e:
            raise AuthenticationFailed("Invalid bearer token header.") from e
        password = stackademy_password()
        if not password or not hmac.compare_digest(token.encode(), password.encode()):
            raise AuthenticationFailed("Invalid bearer token.")
        return (AnonymousUser(), token)

    def authenticate_header(self, request) -> str:
        """
        Return the ``WWW-Authenticate`` header of a 401 response.

        Without it, Django REST Framework answers an unauthenticated request with a 403.

        :param request: The request.
        :returns: ``Bearer realm="api"``.
        """
        return f'{self.keyword} realm="api"'


class HasStackademyBearerToken(BasePermission):
    """Allow only the requests that :class:`StackademyBearerAuthentication` authenticated."""

    def has_permission(self, request, view) -> bool:
        """
        Return whether the request was authenticated by a Stackademy bearer token.

        :param request: The request.
        :param view: The view.
        :returns: True when the request has an auth token.
        """
        return request.auth is not None


class StackademyCourseCatalogueView(SmarterUnauthenticatedAPIView):
    """
    The fictional Stackademy University's course catalogue.

    A ``GET`` returns the courses, filtered by the optional query parameters ``course_id``,
    ``max_cost`` and ``description``, a keyword that the course's description must contain.
    A request must send the Stackademy password as a bearer token, or it gets a 401.
    """

    authentication_classes = [StackademyBearerAuthentication]
    permission_classes = [HasStackademyBearerToken]

    def catalogue(self) -> list[SmarterDictType]:
        """
        Return every course in the catalogue.

        :returns: The courses.
        :raises SmarterConfigurationError: If ``stackademy_courses.json`` is not valid JSON.
        """
        courses = load_courses(STACKADEMY_COURSES)
        return courses

    def get(self, request: Request, *args, **kwargs):
        """
        Return the courses that match the request's query parameters.

        A ``course_id`` or a ``max_cost`` that is not a number is ignored, rather than refused. ``description`` is
        matched in any case.

        .. code-block:: text

            GET /api/v1/demos/stackademy/course-catalogue/?max_cost=500&description=python

        :param request: The request.
        :returns: A list of the courses, empty if none matches.
        :raises SmarterConfigurationError: If ``stackademy_courses.json`` is not valid JSON.
        """
        course_id = request.query_params.get("course_id")
        max_cost = request.query_params.get("max_cost")
        description = request.query_params.get("description")

        filtered = self.catalogue()

        if course_id is not None:
            try:
                course_number = int(course_id)
                filtered = [c for c in filtered if c["course_id"] == course_number]
            except ValueError:
                pass

        if max_cost is not None:
            try:
                cost_limit = float(max_cost)
                filtered = [c for c in filtered if c["cost"] <= cost_limit]
            except ValueError:
                pass

        if description is not None:
            filtered = [c for c in filtered if description.lower() in c["description"].lower()]

        return Response(filtered, status=status.HTTP_200_OK)
