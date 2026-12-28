# pylint: disable=R0801
"""The view of a reserved endpoint of the prompt app's REST api: :class:`SmarterChatApiViewSet`."""

from django.http import HttpRequest

from smarter.apps.core.account.api.token_authentication_helpers import (
    SmarterAuthenticatedAPIView,
)


class SmarterChatApiViewSet(SmarterAuthenticatedAPIView):
    """
    The view of ``/api/v1/prompts/smarter/<provider_name>/``, which is reserved.

    It implements no method, so every authenticated request is answered with ``405 Method Not Allowed``. A chat is sent
    to its LLMClient's own api instead.
    """

    provider_name: str
    """The name of the LLM provider, from the url."""

    def setup(self, request: HttpRequest, *args, **kwargs):
        """
        Set up the view, and move the url's ``provider_name`` from ``self.kwargs`` to ``self.provider_name``.

        :param request: The request.
        :param args: Positional arguments passed to the parent's ``setup()``.
        :param kwargs: The url's keyword arguments, including ``provider_name``.
        """
        super().setup(request, *args, **kwargs)
        self.provider_name = self.kwargs.pop("provider_name")
