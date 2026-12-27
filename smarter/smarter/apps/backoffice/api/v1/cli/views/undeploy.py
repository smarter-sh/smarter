# pylint: disable=W0613
"""
The cli api's ``undeploy`` command, ``/api/v1/cli/undeploy/<kind>/?name=<name>``: undo a resource's deployment.

It is what ``smarter undeploy <kind> <name>`` calls.
"""

from smarter.lib import logging

from .base import CliBaseApiView

logger = logging.getSmarterLogger(__name__)


class ApiV1CliUndeployApiView(CliBaseApiView):
    """
    Undo the deployment of a resource, with the broker of its kind.

    The resource itself is kept.

    It is the reverse of :class:`~smarter.apps.backoffice.api.v1.cli.views.deploy.ApiV1CliDeployApiView`. A kind that
    can't be deployed answers with an error.
    """

    @property
    def formatted_class_name(self) -> str:
        """Return the view's class name, as log and error messages show it."""
        inherited_class = super().formatted_class_name
        return f"{inherited_class}.{ApiV1CliUndeployApiView.__name__}[{id(self)}]"

    def post(self, request, kind: str, *args, **kwargs):
        """
        Undeploy the resource of a kind whose name is in the ``name`` query parameter.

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
        response = self.broker.undeploy(request=request, kwargs=kwargs)
        return response
