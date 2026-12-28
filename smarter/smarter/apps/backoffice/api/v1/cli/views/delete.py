# pylint: disable=W0613
"""
The cli api's ``delete`` command, ``/api/v1/cli/delete/<kind>/?name=<name>``: delete a resource.

It is what ``smarter delete <kind> <name>`` calls.
"""

from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.lib import logging

from .base import CliBaseApiView

logger = logging.getSmarterLogger(__name__)


class ApiV1CliDeleteApiView(CliBaseApiView):
    """
    Delete a resource, with the broker of its kind.

    The broker checks that the user may delete it. A kind whose resources can't be deleted answers with an error. The
    journal entry names the resource by its record locator, which is read before the resource is gone.
    """

    @property
    def formatted_class_name(self) -> str:
        """Return the view's class name, as log and error messages show it."""
        inherited_class = super().formatted_class_name
        this_class = f".{ApiV1CliDeleteApiView.__name__}[{id(self)}]"
        return f"{inherited_class}{self.formatted_text(this_class)}"

    def post(self, request, kind: str, *args, **kwargs):
        """
        Delete the resource of a kind whose name is in the ``name`` query parameter.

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
        # its journal entry names the resource, whose record locator is found while it still exists.
        self.broker.journal_resource_locator(SmarterJournalCliCommands.DELETE)
        response = self.broker.delete(request=request, kwargs=kwargs)
        return response
