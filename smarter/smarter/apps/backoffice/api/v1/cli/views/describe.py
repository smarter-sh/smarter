# pylint: disable=W0613
"""
The cli api's ``describe`` command, ``/api/v1/cli/describe/<kind>/?name=<name>``: return a resource as a manifest.

It is what ``smarter describe <kind> <name>`` calls.
"""

from smarter.lib import logging

from .base import APIV1CLIViewError, CliBaseApiView

logger = logging.getSmarterLogger(__name__)


class ApiV1CliDescribeApiView(CliBaseApiView):
    """
    Return a resource as a manifest, with the broker of its kind.

    The manifest is the resource's current state, in the form that ``apply`` accepts, plus a ``status`` section that
    ``apply`` ignores. So a user can describe a resource, edit the manifest, and apply it again.
    """

    @property
    def formatted_class_name(self) -> str:
        """Return the view's class name, as log and error messages show it."""
        inherited_class = super().formatted_class_name
        this_class = f".{ApiV1CliDescribeApiView.__name__}[{id(self)}]"
        return f"{inherited_class}{self.formatted_text(this_class)}"

    def post(self, request, kind: str, *args, **kwargs):
        """
        Describe, as a manifest, the resource named in the ``name`` query parameter.

        Brokered and journaled.

        :param request: The request.
        :param kind: The resource's kind, e.g. ``LLMClient``.
        :returns: The journaled json response.
        """
        logger.debug(
            "called with request=%s, args=%s, kwargs=%s",
            request,
            args,
            kwargs,
        )
        if self.broker is None:
            raise APIV1CLIViewError(f"No broker found for manifest kind '{self.manifest_kind}'.")
        response = self.broker.describe(request, *args, **kwargs)
        return response

    def get(self, request, kind, *args, **kwargs):
        """
        Describe, as a manifest, the resource named in the ``name`` query parameter.

        Brokered and journaled.

        :param request: The request.
        :param kind: The resource's kind, e.g. ``LLMClient``.
        :returns: The journaled json response.
        """

        logger.debug(
            "called with request=%s, args=%s, kwargs=%s",
            request,
            args,
            kwargs,
        )
        if self.broker is None:
            raise APIV1CLIViewError(f"No broker found for manifest kind '{self.manifest_kind}'.")
        response = self.broker.describe(request, *args, **kwargs)
        return response
