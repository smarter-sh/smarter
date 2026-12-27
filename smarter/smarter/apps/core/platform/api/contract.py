"""
A mixin for REST API list views whose JSON follows a published schema.

A developer who calls the REST API, or generates a client for it, relies on its OpenAPI document. The document is
generated from Pydantic models, such as those in :mod:`smarter.apps.frontoffice.llmclient.contract.models`, one for a
row of each list. If a view built its JSON in another way, the document could promise a field that the response lacks.
With :class:`ContractListMixin`, a view builds its response from the same model as the document.

The OpenAPI document is built in :mod:`smarter.apps.backoffice.api.v1.contract.openapi`.
"""

from http import HTTPStatus

from pydantic import BaseModel, JsonValue
from rest_framework.request import Request
from rest_framework.response import Response


class ContractListMixin:
    """
    Makes a list view return each of its rows as the model that the API's documentation promises.

    A client that lists its Secrets with the REST API receives a JSON list. Each item has exactly the fields of the
    model in the OpenAPI document, because the view builds the item with that model. The lists of accounts, contacts,
    user profiles, LLMClients, plugins and Secrets work this way.

    To use it, put it before the DRF list view among the base classes, and set :attr:`contract_model`:

    .. code-block:: python

        class SecretListView(ContractListMixin, SmarterAdminListAPIView):
            contract_model = SecretApiSecret

    **What a view defines**

    - :attr:`contract_model`: the Pydantic model of one row, with a ``from_model()`` class method that builds it from
      the row.
    - ``get_queryset()``: the rows that the user may list.
    - :meth:`item`, only if a row needs the request as well. For example, whether the user may delete the resource
      depends on who asks.

    The whole queryset is returned, in one response without pages.
    """

    contract_model: type[BaseModel]
    """
    The contract model of one row.

    It must have a ``from_model(row)`` classmethod.
    """

    def item(self, row) -> JsonValue:
        """
        Return the JSON of one row, built by :attr:`contract_model`.

        :param row: A row of the view's queryset, a :class:`django.db.models.Model`.
        :returns: The row's JSON.
        """
        return self.contract_model.from_model(row).model_dump(mode="json")  # type: ignore[attr-defined]

    def list(self, request: Request, *args, **kwargs) -> Response:  # pylint: disable=unused-argument
        """
        Return every row of the view's queryset, each built by :meth:`item`.

        :param request: The request.
        :param args: The positional arguments of the URL, unused.
        :param kwargs: The keyword arguments of the URL, unused.
        :returns: The response, a JSON list.
        """
        return Response([self.item(row) for row in self.get_queryset()], status=HTTPStatus.OK)  # type: ignore[attr-defined]


__all__ = ["ContractListMixin"]
