# pylint: disable=W0613
"""
The cli api's ``example-manifest`` command, ``/api/v1/cli/example-manifest/<kind>/``: return an example manifest.

It is what ``smarter manifest <kind>`` calls.
"""

from django.http import HttpResponseNotAllowed

from smarter.common.const import SmarterHttpMethods
from smarter.lib import logging
from smarter.lib.django import waffle

from .base import CliBaseApiView

logger = logging.getSmarterLogger(__name__)


class ApiV1CliManifestApiView(CliBaseApiView):
    """
    Return an example manifest of a kind, with the kind's broker.

    A user starts a new resource by editing the example. The view is public: it needs no API key, because an example
    holds nothing of any account.
    """

    # make this view public
    authentication_classes = ()
    permission_classes = ()

    @property
    def formatted_class_name(self) -> str:
        """Return the view's class name, as log and error messages show it."""
        inherited_class = super().formatted_class_name
        this_class = f".{ApiV1CliManifestApiView.__name__}[{id(self)}]"
        return f"{inherited_class}{self.formatted_text(this_class)}"

    def post(self, request, kind, *args, **kwargs):
        """
        Return an example manifest of a kind.

        Brokered and journaled.

        :param request: The request.
        :param kind: The resource's kind, e.g. ``LLMClient``.
        :returns: The journaled json response.
        """
        if self.broker is None:
            raise ValueError(f"No broker found for kind '{kind}' in {self.formatted_class_name}")
        return self.broker.example_manifest(request=request, kwargs=kwargs)

    def get(self, request, kind, *args, **kwargs):
        """
        Return an example manifest of a kind, if GET requests are allowed.

        :param request: The request.
        :param kind: The kind, e.g. ``LLMClient``.
        :param args: Unused.
        :param kwargs: The url's other arguments, which are given to the broker.
        :returns: The journaled JSON response, or a 405 while the Waffle switch ``ALLOW_API_GET`` is off.
        """
        logger.debug(
            "called with request=%s, args=%s, kwargs=%s",
            request,
            args,
            kwargs,
        )
        if not waffle.switch_is_active(waffle.SmarterWaffleSwitches.ALLOW_API_GET):
            logger.error(
                "is not allowed because %s switch is inactive.",
                waffle.SmarterWaffleSwitches.ALLOW_API_GET,
            )
            return HttpResponseNotAllowed(permitted_methods=[SmarterHttpMethods.POST])

        if self.broker is None:
            raise ValueError(f"No broker found for kind '{kind}' in {self.formatted_class_name}")

        response = self.broker.example_manifest(request=request, kwargs=kwargs)
        return response
