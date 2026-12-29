"""
An LLMClient's manifest: its page, which the single-page console renders, and its JSON, for the workbench.

:class:`LLMClientDetailView` is the page, and :class:`LLMClientManifestEditorView` returns the manifest as JSON for the
Prompt Engineer's Workbench's Manifest tab.
"""

from http import HTTPStatus

from django.http import HttpRequest, HttpResponse, JsonResponse

from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.apps.core.platform.console.app import ConsoleAppView
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.lib import logging
from smarter.lib.django import waffle

from .prompt_deployment_view import (
    readable_llmclient,
)


def should_log(level):
    """
    Return whether the module's DEBUG and INFO messages are logged.

    :param level: The message's level, which is ignored.
    :returns: True if the ``PROMPT_LOGGING`` waffle switch is on.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.PROMPT_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class LLMClientManifestEditorView(SmarterAuthenticatedNeverCachedWebView):
    r"""
    Return an LLMClient's manifest, as JSON, for the manifest editor of the workbench.

    The workbench, ``@smarter/workbench``, renders the ``@smarter/manifest-editor`` component in its Console's Manifest
    tab, and fetches the manifest from this view when the tab is first opened. The manifest is the one that the resource
    api returns, the cli api's describe as the LLMClient's owner
    (:func:`smarter.apps.backoffice.console.resource_detail.manifest_yaml`). The editor saves it with the cli api, as
    the signed-in user, and the workbench then reloads the LLMClient's configuration.

    A user who may not read the LLMClient gets the same ``404`` as for an unknown id, by the rule of the workbench's
    other tabs (:func:`~smarter.apps.backoffice.prompt.views.detailviews.prompt_deployment_view.readable_llmclient`).

    .. code-block:: text

        GET /api/web/prompt/llm-clients/<str:hashed_id>/manifest/
        {"manifest": "apiVersion: smarter.sh/v1\\nkind: LLMClient\\n..."}
    """

    @property
    def formatted_class_name(self) -> str:
        """
        Return the view's name and id, formatted for messages.

        :returns: The name, with the module's path.
        """
        class_name = f"{__name__}.{LLMClientManifestEditorView.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    def get(self, request: HttpRequest, *args, **kwargs) -> HttpResponse:
        """
        Return the LLMClient's manifest, as YAML in JSON: ``{"manifest": "<yaml>"}``.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The url's keyword arguments: ``hashed_id``.
        :returns: The manifest; ``404`` for an unknown LLMClient or one that the user may not read; or ``500`` if the
            LLMClient can't be described.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.console.resource_detail import manifest_yaml

        llmclient = readable_llmclient(request, kwargs.get("hashed_id"))
        if llmclient is None:
            logger.debug(
                "no llmclient %s for user %s",
                kwargs.get("hashed_id"),
                request.user.pk,
            )
            return JsonResponse({"error": "LLMClient not found."}, status=HTTPStatus.NOT_FOUND)
        manifest, error = manifest_yaml(SAMKinds.LLM_CLIENT.value, llmclient)
        if manifest is None:
            logger.error("could not describe %s: %s", llmclient, error)
            return JsonResponse({"error": error}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
        return JsonResponse({"manifest": manifest})


class LLMClientDetailView(ConsoleAppView):
    """
    An llmclient's manifest page, ``/workbench/llm-clients/<hashed_id>/manifest/``: the single-page console's.

    The console reads the manifest from the resource api, which finds the llmclient if the user may read it, as for
    every other kind's manifest page. Django keeps this view at the path it served the page at, so that its url name,
    and ``LLMClient.manifest_url``, still reverse.
    """
