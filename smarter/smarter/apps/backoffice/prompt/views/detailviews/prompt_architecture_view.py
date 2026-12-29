"""
The api of the workbench's Architecture tab: :class:`LLMClientArchitectureView`.

The tab draws the tree of the SAM resources that the LLMClient is built from: the Provider, plugins, MCPClients,
Guardrails and API key that it uses, and, recursively, what those use, such as Connections and Secrets. Each resource is
a card with its kind, its name and its owner, which opens the resource's manifest page. Beneath the tree, the tab
suggests what an LLMClient without a Guardrail, tools, styles or an API key could add, with links to the pages where
those are listed.

The workbench, the ``@smarter/workbench`` React app, renders the tab with ``@smarter/llmclient-architecture``, whose
contract is :mod:`smarter.apps.backoffice.prompt.views.detailviews.architecture_contract`, and calls the api when the
tab is first opened.
"""

from http import HTTPStatus

from django.http import HttpRequest, HttpResponse, JsonResponse

from smarter.apps.backoffice.console.dependency_tree import DependencyTree
from smarter.apps.backoffice.guardrail.urls import GuardrailReverseNames
from smarter.apps.backoffice.llmtool.extension.urls import ExtensionReverseNames
from smarter.apps.backoffice.llmtool.urls import PluginReverseNames
from smarter.apps.backoffice.mcpclient.urls import MCPClientReverseNames
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.apps.core.drf.urls import AuthTokenReverseNames
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.lib import logging
from smarter.lib.django.shortcuts import reverse
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .architecture_contract import (
    LLMClientArchitecture,
    LLMClientArchitectureLinks,
)
from .prompt_deployment_view import (
    readable_llmclient,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


class LLMClientArchitectureView(SmarterAuthenticatedNeverCachedWebView):
    """
    Return an LLMClient's architecture, as JSON, for the workbench's Architecture tab.

    The architecture is an
    :class:`~smarter.apps.backoffice.prompt.views.detailviews.architecture_contract.LLMClientArchitecture`: the tree of
    :func:`~smarter.apps.backoffice.console.dependency_tree.dependency_tree`, as the signed-in user may see it, whether
    the chat is styled, and the urls of the web console's list pages. A resource that the user may not read has only its
    kind and record locator.

    The response is never cached, so that the tab shows the LLMClient as it is when the workbench is reloaded.

    .. code-block:: text

        GET /api/web/prompt/llm-clients/<str:hashed_id>/architecture/
        {"tree": {"kind": "LLMClient", "name": "stackademy_sql", "owner": "Ada Lovelace (ada)", ...,
                  "children": [{"kind": "SqlPlugin", ...}]},
         "styled": false,
         "links": {"guardrailsUrl": "/guardrail/", ...}}
    """

    http_method_names = ["get"]

    @property
    def formatted_class_name(self) -> str:
        """
        Return the view's name and id, formatted for messages.

        :returns: The name, with the module's path.
        """
        class_name = f"{__name__}.{LLMClientArchitectureView.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    def get(self, request: HttpRequest, *args, **kwargs) -> HttpResponse:
        """
        Return the LLMClient's architecture.

        The tree's root is the LLMClient of the url's hashed id itself, not one found by its name, which users of other
        accounts may have too.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The url's keyword arguments: ``hashed_id``.
        :returns: The architecture, or ``404`` if there is no such LLMClient, or the user may not read it.
        """
        llmclient = readable_llmclient(request, kwargs.get("hashed_id"))
        if llmclient is None:
            logger.debug(
                "no llmclient %s for user %s",
                kwargs.get("hashed_id"),
                request.user.pk,
            )
            return JsonResponse({"error": "LLMClient not found."}, status=HTTPStatus.NOT_FOUND)
        kind = SAMKinds.LLM_CLIENT.value
        tree = DependencyTree(request.user).node(kind, llmclient)
        architecture = LLMClientArchitecture(
            tree=tree,
            styled=bool(llmclient.styles),
            links=LLMClientArchitectureLinks(
                guardrails_url=reverse(GuardrailReverseNames.namespace, GuardrailReverseNames.listview),
                plugins_url=reverse(PluginReverseNames.namespace, PluginReverseNames.listview),
                extensions_url=reverse(ExtensionReverseNames.namespace, ExtensionReverseNames.listview),
                mcp_clients_url=reverse(MCPClientReverseNames.namespace, MCPClientReverseNames.listview),
                api_keys_url=reverse(AuthTokenReverseNames.namespace, AuthTokenReverseNames.listview),
            ),
        )
        logger.debug("architecture of %s", llmclient)
        return JsonResponse(architecture.to_json())
