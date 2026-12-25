"""
URL configuration for Smarter deployed LLMClients.

Endpoints
~~~~~~~~~~~~~~~~~~~~~~~~

.. list-table::
   :header-rows: 1

   * - Endpoint
     - Description
   * - /
     - Named llmclient configuration view
   * - /config/
     - Named llmclient configuration view
   * - /prompt/
     - Default llmclient API view
   * - /feedback/
     - A person's like or dislike of one of the LLM's messages
   * - /jsi18n/
     - The message catalog of the page that a browser sees at the endpoints, in the browser's language

The api views answer POST. While the ``llmclient_enable_endpoints_page`` waffle switch is active, a GET
or HEAD of any of them, e.g. from a browser, receives a page with the curl commands that call them.

.. seealso::

    - :class:`smarter.apps.backoffice.prompt.views.PromptConfigView`
    - :class:`smarter.apps.frontoffice.llmclient.api.v1.views.default.DefaultLLMClientApiView`
    - :class:`smarter.apps.frontoffice.llmclient.views.endpoints.LLMClientEndpointsView`
"""

# from django.contrib import admin
from django.http import Http404, HttpRequest, HttpResponse
from django.urls import path
from django.views.i18n import JavaScriptCatalog

from smarter.apps.backoffice.prompt.views.detailviews import (
    PromptAttachmentView,
    PromptConfigView,
    PromptFeedbackView,
    PromptTranscriptionView,
)
from smarter.apps.core.platform.sam.apps import app_is_enabled, get_sam_app
from smarter.apps.frontoffice.llmclient.api.v1.views.default import (
    DefaultLLMClientApiView,
)
from smarter.apps.frontoffice.llmclient.views.endpoints import browser_friendly
from smarter.common.conf import smarter_settings
from smarter.lib.django.http import error_handlers

config_view = browser_friendly(PromptConfigView.as_view())


def llmclients_disabled(request: HttpRequest) -> HttpResponse:
    """
    Answer 404: the llmclient app is disabled, with ``SMARTER_APP_LLMCLIENT_ENABLE=false``, and serves no LLMClients.

    :param request: The request.
    :raises Http404: Always.
    """
    raise Http404("LLMClients are disabled on this platform.")


llmclients_enabled = app_is_enabled(get_sam_app("app_llmclient_enable"), smarter_settings)

if llmclients_enabled:
    urlpatterns = [
        path("", config_view, name="llmclient_config"),
        # Alias for 'console_home' so that templates shared with the web console
        # (e.g. error pages) can resolve this name regardless of which
        # django-hosts urlconf is active for the current request.
        path("", config_view, name="console_home"),
        path("config/", config_view, name="llmclient_named_config"),
        path("prompt/", browser_friendly(DefaultLLMClientApiView.as_view()), name="llmclient_named_chat"),
        path("feedback/", browser_friendly(PromptFeedbackView.as_view()), name="llmclient_named_feedback"),
        path(
            "transcription/",
            browser_friendly(PromptTranscriptionView.as_view()),
            name="llmclient_named_transcription",
        ),
        path(
            "attachments/",
            browser_friendly(PromptAttachmentView.as_view()),
            name="llmclient_named_attachments",
        ),
    ]
else:
    # a disabled llmclient app serves no LLMClients. See smarter.apps.core.platform.sam.apps. The error pages
    # still reverse 'console_home'.
    urlpatterns = [
        path("", llmclients_disabled, name="console_home"),
    ]

# the endpoints page is a React app, whose text is in the djangojs catalog. See smarter.urls.console.
urlpatterns += [
    path("jsi18n/", JavaScriptCatalog.as_view(domain="djangojs"), name="javascript-catalog"),
]

# Error pages that close their database connections. See smarter.lib.django.http.error_handlers.
handler400 = error_handlers.bad_request
handler403 = error_handlers.permission_denied
handler404 = error_handlers.page_not_found
handler500 = error_handlers.server_error

__all__ = ["urlpatterns", "handler400", "handler403", "handler404", "handler500"]
