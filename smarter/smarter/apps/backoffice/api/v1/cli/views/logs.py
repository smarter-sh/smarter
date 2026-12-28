# pylint: disable=W0613
"""
The cli api's ``logs`` command, ``/api/v1/cli/logs/<kind>/?name=<name>``: return a resource's logs.

It is what ``smarter logs <kind> <name>`` calls.
"""

from smarter.lib import logging

from .base import CliBaseApiView

logger = logging.getSmarterLogger(__name__)


class ApiV1CliLogsApiView(CliBaseApiView):
    """
    Return the logs of a resource, with the broker of its kind.

    A kind whose broker keeps no logs answers with an error.
    """

    @property
    def formatted_class_name(self) -> str:
        """Return the view's class name, as log and error messages show it."""
        inherited_class = super().formatted_class_name
        this_class = f".{ApiV1CliLogsApiView.__name__}[{id(self)}]"
        return f"{inherited_class}{self.formatted_text(this_class)}"

    def post(self, request, kind, *args, **kwargs):
        """
        Return the logs of the resource named in the ``name`` query parameter.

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
            raise ValueError(f"No broker found for kind '{kind}' in {self.formatted_class_name}")
        response = self.broker.logs(request=request, kwargs=kwargs)
        return response
