# pylint: disable=W0613
"""
API view for the Dashboard "Getting Started" React component.

Returns the onboarding steps of a new user, each with whether the user has
done it and a link to the console page where it is done. A step is done only
by the user's own resources: the built-in and shared LLMClients and plugins
that every user can see don't count. The React component keeps showing the
steps for a while after every step is done, then hides itself.
"""

from http import HTTPStatus

from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, JsonResponse

from smarter.apps.backoffice.dashboard.views.views.api.my_resources import get_secrets
from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.llmtool.urls import PluginReverseNames
from smarter.apps.backoffice.prompt.urls import PromptReverseNames
from smarter.apps.core.account.models import (
    User,
    UserProfile,
    get_resolved_user,
    user_administers_account,
)
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.drf.urls import AuthTokenReverseNames
from smarter.apps.core.secret.urls import SecretReverseNames
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.django.shortcuts import reverse
from smarter.lib.django.views import SmarterAuthenticatedWebView


class GettingStartedView(SmarterAuthenticatedWebView):
    """
    The onboarding steps of the user, and whether each is done.

    The API key step is only for users who administer their account, who are the only users that may
    create API keys: see :func:`~smarter.apps.core.account.models.user_profile.user_administers_account`.

    Response shape:

    .. code-block:: json

        {
            "steps": [
                {
                    "name": "Store a Secret",
                    "description": "Keep LLM provider and connection credentials encrypted.",
                    "done": true,
                    "url": "/secret/"
                }
            ]
        }
    """

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the user's getting-started steps, and whether each is done.

        :param request: The request.
        :returns: The steps, as JSON, in the shape the class docstring shows.
        """
        user = get_resolved_user(request.user)
        if not isinstance(user, User):
            # unreachable: SmarterAuthenticatedWebView only lets a signed in user through.
            raise PermissionDenied("The getting-started steps of an anonymous user are not available.")
        user_profile = UserProfile.get_cached_object(user=user)  # type: ignore
        steps = []
        if user_administers_account(user, user_profile):
            steps.append(
                {
                    "name": "Create an API key",
                    "description": "Authenticate the Smarter CLI and the REST API.",
                    "done": SmarterAuthToken.objects.filter(user=user).exists(),
                    "url": reverse(AuthTokenReverseNames.namespace, AuthTokenReverseNames.listview),
                }
            )
        steps += [
            {
                "name": "Store a Secret",
                "description": "Keep LLM provider and connection credentials encrypted.",
                "done": get_secrets(user_profile=user_profile) > 0,
                "url": reverse(SecretReverseNames.namespace, SecretReverseNames.listview),
            },
            {
                "name": "Create an LLM Client",
                "description": "Configure an LLM, its system prompt and its tools.",
                "done": LLMClient.objects.filter(user_profile=user_profile).exists(),
                "url": reverse(PromptReverseNames.namespace, PromptReverseNames.listview),
            },
            {
                "name": "Add a Plugin",
                "description": "Give your LLM Client data and tools to work with.",
                "done": PluginMeta.objects.filter(user_profile=user_profile).exists(),
                "url": reverse(PluginReverseNames.namespace, PluginReverseNames.listview),
            },
            {
                "name": "Deploy an LLM Client",
                "description": "Publish it to its own URL for your users and applications.",
                "done": LLMClient.objects.filter(user_profile=user_profile, deployed=True).exists(),
                "url": reverse(PromptReverseNames.namespace, PromptReverseNames.listview),
            },
        ]
        return JsonResponse({"steps": steps}, status=HTTPStatus.OK)
