# pylint: disable=unused-argument
"""
Writes the log of API requests and of the use of API keys, and keeps cached tags current.

An operator who investigates a problem starts with the log. Which request failed, and why? Is somebody trying keys that
don't exist? The views and the authentication announce these events with Django signals, and the receivers in this
module write them down. Because this is the only place that does, every request is logged in the same form, and personal
data is kept out of the log in one place.

**What it provides**

- **API requests**: :func:`handle_api_request_initiated` and :func:`handle_api_request_completed` log a request's view,
  path, method and user. :func:`handle_api_request_failed` logs a failure, with its stack trace if it is a server error.
- **API keys**: :func:`handle_smarter_token_authentication_request`,
  :func:`handle_smarter_token_authentication_success` and :func:`handle_smarter_token_authentication_failure`.
- **Tags**: :func:`tags_changed` discards the cached tags of a resource when they change.

**Rules**

- A user appears in the log as an id, never as a username, which is often a person's name. An API key is masked.
- An invalid request is the client's error, and is logged as a warning, with the description that the client received. A
  500 is Smarter's own error, and is logged at ERROR with its stack trace.
- The ``RECEIVER_LOGGING`` waffle switch turns on this module's entries below WARNING.

**Where the rest is**

- The signals are in :mod:`smarter.apps.core.platform.signals` and :mod:`smarter.apps.core.platform.api.signals`.
- The permanent record of the requests, which people can search, is the journal: :mod:`smarter.apps.core.journal`.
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
    :param kwargs: The rest of the signal's arguments.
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
    :param kwargs: The rest of the signal's arguments.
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

    A 500 is a bug, so it logs the exception itself. A client error, e.g. a missing API key or an invalid manifest, logs
    the description that the client is told, so that the log says what the client did wrong without repeating anything
    the client didn't already see.

    The sender sends this signal from inside its ``except`` block, so the exception being handled is still current, and
    ``exc_info=True`` logs its traceback.

    :param sender: The signal's sender.
    :param instance: The view that handled the request.
    :param request: The request.
    :param response: The response, if the view returned one before it failed, unused.
    :param exception: The exception that failed the request.
    :param status: The HTTP status of the error response.
    :param description: The error description returned to the client, or None for the exception's own message.
    :param kwargs: The rest of the signal's arguments.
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
    Invalidate the cached list of a resource's tags when its tags change.

    :param sender: The m2m through model.
    :param instance: The instance whose many-to-many relation changed.
    :param action: The m2m_changed action. Only ``post_add``, ``post_remove`` and ``post_clear`` have an effect.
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
