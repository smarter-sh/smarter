# pylint: disable=W0613
"""
The cli api's ``deploy`` command, ``/api/v1/cli/deploy/<kind>/?name=<name>``: deploy a resource.

It is what ``smarter deploy <kind> <name>`` calls.
"""

from smarter.lib import logging

from .base import CliBaseApiView

logger = logging.getSmarterLogger(__name__)


class ApiV1CliDeployApiView(CliBaseApiView):
    """
    Deploy a resource, with the broker of its kind.

    What deploying means is the kind's own: an LLMClient, for example, gets a public url. A kind that can't be deployed
    answers with an error; the ``resources`` command says which kinds can. The work is usually done afterwards, by a
    Celery task, so the response doesn't mean that the resource is ready.
    """

    @property
    def formatted_class_name(self) -> str:
        """Return the view's class name, as log and error messages show it."""
        inherited_class = super().formatted_class_name
        this_class = f".{ApiV1CliDeployApiView.__name__}[{id(self)}]"
        return f"{inherited_class}{self.formatted_text(this_class)}"

    def post(self, request, kind: str, *args, **kwargs):
        """
        Deploy the resource of a kind whose name is in the ``name`` query parameter.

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
        response = self.broker.deploy(request=request, kwargs=kwargs)
        return response
