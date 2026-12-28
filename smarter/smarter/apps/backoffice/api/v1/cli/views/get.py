# pylint: disable=W0613
"""
The cli api's ``get`` command, ``/api/v1/cli/get/<kind>/``: list the resources of a kind.

It is what ``smarter get <kind>`` calls, and what prints the cli's tables.
"""

from typing import Union

from smarter.apps.core.annotation.const import ANNOTATION_SELECTOR_PARAM
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .base import CliBaseApiView

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.API_LOGGING])


class ApiV1CliGetApiView(CliBaseApiView):
    """
    List the resources of a kind that the user may read, with the kind's broker.

    The url's query parameters narrow the list, e.g. ``name``, or an annotation selector, which may be repeated. The
    response is JSON: the rows, and the titles and types of their columns, from which the cli prints a table.
    """

    @property
    def formatted_class_name(self) -> str:
        """Return the view's class name, as log and error messages show it."""
        inherited_class = super().formatted_class_name
        this_class = f".{ApiV1CliGetApiView.__name__}[{id(self)}]"
        return f"{inherited_class}{self.formatted_text(this_class)}"

    def post(self, request, kind: str, *args, **kwargs):
        """
        List the resources of a kind that the requester may read.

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
        # the get criteria, e.g. ?name=..., are the url's query parameters. Brokers read them
        # from their keyword arguments. An annotation selector may be repeated, so it is a list.
        params: dict[str, Union[str, list[str], None]] = (
            {key: self.params.get(key) for key in self.params} if self.params else {}
        )
        if self.params and ANNOTATION_SELECTOR_PARAM in self.params:
            params[ANNOTATION_SELECTOR_PARAM] = self.params.getlist(ANNOTATION_SELECTOR_PARAM)
        response = self.broker.get(request, *args, **{**kwargs, **params})
        return response
