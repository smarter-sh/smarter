"""
The Prompt Passthrough page: the single-page console's (ADR-035), at ``/proxy/passthrough/``.

The page sends a provider's own, native request, e.g. an OpenAI chat completion or an Anthropic message,
through a Proxy that the user may use, and shows the provider's response as it is. It lists the Proxies with
the Proxy app's list api, ``/api/web/proxy/listview/``, and sends through ``/api/web/proxy/passthrough/<name>/<path>``, with the browser's
session: see :mod:`smarter.apps.backoffice.proxy.api.web.passthrough`. Each request is a Proxy request like any other, so it
is charged to the Proxy, the user and the user's account, and a budget's resource lock refuses it.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class ProxyPassthroughPageView(ConsoleAppView):
    """
    The Prompt Passthrough page, ``/proxy/passthrough/``: the single-page console's.

    The page exists while ``smarter_settings.app_proxy_enable`` is set, as the rest of the Proxy app: otherwise the
    app's urls are not mounted, and the console's session says that the page is off.
    """
