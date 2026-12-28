# pylint: disable=W0613
"""
The cli api's ``json-schema`` command, ``/api/v1/cli/json-schema/<kind>/``: return the JSON Schema of a kind's manifest.

Editors validate and complete manifests with it, e.g. the Smarter extension of VS Code.
"""

from .base import CliBaseApiView


class ApiV1CliSchemaApiView(CliBaseApiView):
    """
    Return the JSON Schema of a kind's manifest, with the kind's broker.

    The schema is generated from the Pydantic model that validates the manifest. The view is public: it needs no API
    key, because the web console's documentation pages and editors read it too.
    """

    # make this view public
    authentication_classes = ()
    permission_classes = ()

    @property
    def formatted_class_name(self) -> str:
        """Return the view's class name, as log and error messages show it."""
        inherited_class = super().formatted_class_name
        this_class = f".{ApiV1CliSchemaApiView.__name__}[{id(self)}]"
        return f"{inherited_class}{self.formatted_text(this_class)}"

    def post(self, request, kind: str, *args, **kwargs):
        """
        Return the JSON Schema of a kind's manifest.

        Brokered and journaled.

        :param request: The request.
        :param kind: The resource's kind, e.g. ``LLMClient``.
        :returns: The journaled json response.
        """
        if self.broker is None:
            raise ValueError(f"No broker found for kind '{kind}' in {self.formatted_class_name}")
        return self.broker.schema(request=request, kwargs=kwargs)

    def get(self, request, kind: str, *args, **kwargs):
        """
        Return the JSON Schema of a kind's manifest.

        Brokered and journaled.

        :param request: The request.
        :param kind: The resource's kind, e.g. ``LLMClient``.
        :returns: The journaled json response.
        """
        if self.broker is None:
            raise ValueError(f"No broker found for kind '{kind}' in {self.formatted_class_name}")
        response = self.broker.schema(request=request, kwargs=kwargs)
        return response
