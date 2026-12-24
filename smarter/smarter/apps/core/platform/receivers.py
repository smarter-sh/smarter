# pylint: disable=unused-argument
"""
Django signal receivers of the platform app.

They log the platform's own signals: an api request's start, end and failure
(:mod:`smarter.apps.core.platform.signals`), and token authentication's request, success and failure
(:mod:`smarter.apps.core.platform.api.signals`), whichever app sends them. A user is logged by id, never by
username, which is often a person's name, and a token only masked. They also keep a
:class:`~smarter.apps.core.platform.models.MetaDataModel`'s cached tags current.
"""

from http import HTTPStatus
from typing import Optional

from django.db.models.signals import m2m_changed
from django.dispatch import receiver
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .api.signals import (
    smarter_token_authentication_failure,
    smarter_token_authentication_request,
    smarter_token_authentication_success,
)
from .models import MetaDataModel
from .signals import (
    api_request_completed,
    api_request_failed,
    api_request_initiated,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.RECEIVER_LOGGING])


def user_for_log(request: Request) -> str:
    """
    Identify the request's user for a log entry, by id, never by username.

    ``str(User)`` is the username, which is often a person's name, so the user itself is never logged.

    :param request: The request.
    :returns: ``user_id=<pk>`` for an authenticated user, ``anonymous`` for an anonymous one, and
        ``N/A`` when the request has no user.
    """
    if not hasattr(request, "user"):
        return "N/A"
    user = request.user
    if not hasattr(user, "is_authenticated"):
        return "N/A"
    if not user.is_authenticated:
        return "anonymous"
    user_id = f"user_id={user.pk}"
    return user_id


@receiver(api_request_initiated, dispatch_uid="api_request_initiated")
def handle_api_request_initiated(sender, instance, request: Request, **kwargs):
    """
    Log the start of an API request: the view's class, path, method and user's id.

    :param sender: The signal's sender.
    :param instance: The view that handles the request.
    :param request: The request.
    """
    logger.info(
        "%s - %s - %s - %s",
        instance.__class__.__name__,
        request.path,
        request.method,
        user_for_log(request),
    )


@receiver(api_request_completed, dispatch_uid="api_request_completed")
def handle_api_request_completed(sender, instance, request: Request, response, **kwargs):
    """
    Log the end of an API request: the view's class, path, method and user's id.

    :param sender: The signal's sender.
    :param instance: The view that handled the request.
    :param request: The request.
    :param response: The response, which is not logged.
    """

    logger.info(
        "%s - %s - %s - %s",
        instance.__class__.__name__,
        request.path,
        request.method,
        user_for_log(request),
    )


@receiver(api_request_failed, dispatch_uid="api_request_failed")
def handle_api_request_failed(
    sender,
    instance,
    request: Request,
    response=None,
    exception: Optional[BaseException] = None,
    status: int = HTTPStatus.INTERNAL_SERVER_ERROR.value,
    description: Optional[str] = None,
    **kwargs,
):
    """
    Log a failed API request: a 500 at ERROR, with its traceback, and any other status at WARNING.

    A 500 is a bug, so it logs the exception itself. A client error, e.g. a missing api key or an
    invalid manifest, logs the description that the client is told, so that the log says what the
    client did wrong without repeating anything the client didn't already see.

    The sender sends this signal from inside its ``except`` block, so the exception being handled
    is still current, and ``exc_info=True`` logs its traceback.

    :param sender: The signal's sender.
    :param instance: The view that handled the request.
    :param request: The request.
    :param response: The response, if the view returned one before it failed (unused).
    :param exception: The exception that failed the request.
    :param status: The http status of the error response.
    :param description: The error description returned to the client, or None for the exception's own message.
    """
    if status == HTTPStatus.INTERNAL_SERVER_ERROR.value:
        logger.error("%s: %s", type(exception), str(exception), exc_info=True)
        return
    logger.warning("%s %s: %s", status, type(exception), description)


@receiver(smarter_token_authentication_request)
def handle_smarter_token_authentication_request(sender, token, url, **kwargs):
    """
    Log a token authentication request, at DEBUG.

    :param sender: The class that sent the signal.
    :param token: The masked token.
    :param url: The request's url.
    :param kwargs: The rest of the signal's arguments.
    """
    logger.debug(
        "sender: %s, token: %s, url: %s",
        sender,
        token,
        url,
    )


@receiver(smarter_token_authentication_success)
def handle_smarter_token_authentication_success(sender, user, token, **kwargs):
    """
    Log a successful token authentication, at DEBUG, with the user's id, never their username.

    :param sender: The class that sent the signal.
    :param user: The authenticated user.
    :param token: The masked token.
    :param kwargs: The rest of the signal's arguments.
    """
    user_id = getattr(user, "pk", None)
    logger.debug(
        "sender: %s, user_id: %s, token: %s",
        sender,
        user_id,
        token,
    )


@receiver(smarter_token_authentication_failure)
def handle_smarter_token_authentication_failure(sender, user, token, error: AuthenticationFailed, **kwargs):
    """
    Log a failed token authentication, as a warning, with the user's id, never their username.

    :param sender: The class that sent the signal.
    :param user: The user, usually anonymous, whose id is None.
    :param token: The masked token.
    :param error: The authentication error.
    :param kwargs: The rest of the signal's arguments.
    """
    user_id = getattr(user, "pk", None)
    logger.warning(
        "sender: %s, user_id: %s, token: %s, error: %s",
        sender,
        user_id,
        token,
        str(error),
    )


@receiver(m2m_changed)
def tags_changed(sender, instance, action, **kwargs):
    """
    Invalidate tags_list when the tags of a MetaDataModel instance change.

    :param sender: The m2m through model.
    :param instance: The instance whose many-to-many relation changed.
    :param action: The m2m_changed action; only ``post_add``, ``post_remove`` and ``post_clear`` act.
    :param kwargs: The rest of the signal's arguments.
    """
    if action not in ("post_add", "post_remove", "post_clear"):
        return
    if not isinstance(instance, MetaDataModel):
        return
    if not instance.pk:
        return
    # the instance's own dict, where cached_property stores tags_list. vars() is typed as a dict.
    vars(instance).pop("tags_list", None)
    instance.invalidate_tags_list()
