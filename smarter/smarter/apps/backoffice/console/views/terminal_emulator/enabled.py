"""
Decides whether the server logs and the terminal can be used, and hides their views while they can't.

- :func:`server_logs_enabled` and :func:`terminal_enabled` say whether each feature is on;
- :func:`require_server_logs` and :func:`require_terminal` decorate the views, which answer with a 404 while it is off.

The terminal gives a shell inside the server's container, so its decorator also refuses every signed-in user who is not
a superuser.
"""

from functools import wraps
from typing import Callable

from django.http import Http404, HttpRequest
from django.http.response import HttpResponseBase

from smarter.common.conf import smarter_settings
from smarter.lib.django.waffle import SmarterWaffleSwitches, switch_is_active


def server_logs_enabled() -> bool:
    """
    Return whether users can view their server logs in the browser.

    This decides whether the Prompt Passthrough page has a Server Logs tab, whether Smarter Chat's Console has a Server
    Logs tab, and whether the Server Logs page and its log stream are found. See :func:`require_server_logs`.

    A user's logs are published to their own log stream only by
    :class:`smarter.lib.logging.middleware.SmarterRequestLogContextMiddleware`, so the logs are viewable only while its
    waffle switch, :attr:`SmarterWaffleSwitches.ENABLE_WEB_CONSOLE_SERVER_LOGS`, is active. Otherwise the stream would
    stay empty.

    :returns: True if ``smarter_settings.app_console_server_logs_enable`` is set and the switch is active.
    """
    return smarter_settings.app_console_server_logs_enable and switch_is_active(
        SmarterWaffleSwitches.ENABLE_WEB_CONSOLE_SERVER_LOGS
    )


def require_server_logs(view: Callable[..., HttpResponseBase]) -> Callable[..., HttpResponseBase]:
    """
    Make a Server Logs view a 404 while server logs are disabled.

    This decorates the Server Logs page and its log stream. The url patterns are registered when Django starts, so the
    waffle switch is checked on each request instead, and takes effect as soon as it changes. See
    :func:`server_logs_enabled`.

    :param view: The view.
    :returns: The view, which raises :class:`django.http.Http404` while server logs are disabled.
    """

    @wraps(view)
    def wrapper(request: HttpRequest, *args, **kwargs) -> HttpResponseBase:
        """
        Call the view, if server logs are enabled.

        :param request: The request.
        :param args: The view's positional arguments.
        :param kwargs: The view's keyword arguments.
        :returns: The view's response.
        :raises Http404: If server logs are disabled.
        """
        if not server_logs_enabled():
            raise Http404("Server logs are disabled.")
        return view(request, *args, **kwargs)

    return wrapper


def terminal_enabled() -> bool:
    """
    Return whether superusers can open a bash shell in the server's container from the web console.

    This decides whether the sidebar has a Terminal item, and whether the Terminal page, its ticket api and its
    WebSocket are found. Only superusers can use them, even while it is True. See :func:`require_terminal` and
    :class:`smarter.apps.backoffice.console.views.terminal_emulator.api.consumers.TerminalConsumer`.

    :returns: True if ``smarter_settings.app_console_terminal_enable`` is set.
    """
    return smarter_settings.app_console_terminal_enable


def require_terminal(view: Callable[..., HttpResponseBase]) -> Callable[..., HttpResponseBase]:
    """
    Make a Terminal view a 404 while the terminal is disabled, and for every user but a superuser.

    An anonymous request reaches the view, whose page sends it to the sign-in page. A signed in user
    who is not a superuser gets a 404, so that the page's existence is not revealed. See
    :func:`terminal_enabled`.

    :param view: The view.
    :returns: The view, which raises :class:`django.http.Http404` while the terminal is disabled,
        or when the user is signed in but is not a superuser.
    """

    @wraps(view)
    def wrapper(request: HttpRequest, *args, **kwargs) -> HttpResponseBase:
        """
        Call the view, if the terminal is enabled and the user may open it.

        An anonymous request is passed to the view, which asks the visitor to sign in.

        :param request: The request.
        :param args: The view's positional arguments.
        :param kwargs: The view's keyword arguments.
        :returns: The view's response.
        :raises Http404: If the terminal is disabled, or the signed-in user is not a superuser.
        """
        if not terminal_enabled():
            raise Http404("The terminal is disabled.")
        user = getattr(request, "user", None)
        if getattr(user, "is_authenticated", False) and not getattr(user, "is_superuser", False):
            raise Http404("The terminal is for superusers only.")
        return view(request, *args, **kwargs)

    return wrapper
