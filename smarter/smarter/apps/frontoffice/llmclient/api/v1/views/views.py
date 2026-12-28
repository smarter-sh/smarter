# pylint: disable=W0718,W0613
"""
The REST API's views of the LLMClients, and of the plugins, API keys, custom domains and extensions of each.

Only superusers may use them: see
:class:`~smarter.apps.core.account.api.token_authentication_helpers.SmarterAdminAPIView`. The views of an LLMClient's
related resources serve only the LLMClients of the user's own account.

``GET`` responses are built from the models of :mod:`smarter.apps.frontoffice.llmclient.contract.models`. A successful
``POST``, ``PATCH`` or ``DELETE`` redirects. Errors of the client are answered with ``400`` and a message that is safe
to disclose, and any other error with ``500`` and a fixed message: see :mod:`smarter.lib.django.http.client_errors`.

Their urls are in :mod:`smarter.apps.frontoffice.llmclient.api.v1.urls`.
"""

from http import HTTPStatus
from typing import Optional

from django.db.models import QuerySet
from django.http import (
    HttpRequest,
    HttpResponseNotFound,
    HttpResponseRedirect,
    JsonResponse,
)
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import NotFound
from rest_framework.request import Request
from rest_framework.response import Response

from smarter.apps.backoffice.llmtool.manifest.controller import SAMPluginControllerError
from smarter.apps.core.account.api.token_authentication_helpers import (
    SmarterAdminAPIView,
    SmarterAdminListAPIView,
)
from smarter.apps.core.account.views.shortcuts import get_visible_or_404
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.customdomain.serializers import CustomDomainSerializer
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.platform.api.contract import ContractListMixin
from smarter.apps.frontoffice.llmclient.contract.models import (
    LLMClientApiCustomDomain,
    LLMClientApiExtension,
    LLMClientApiKey,
    LLMClientApiLLMClient,
    LLMClientApiPlugin,
)
from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,
    LLMClientAPIKey,
    LLMClientExtensions,
    LLMClientPlugin,
)
from smarter.apps.frontoffice.llmclient.serializers import (
    LLMClientAPIKeySerializer,
    LLMClientExtensionsSerializer,
    LLMClientPluginSerializer,
    LLMClientSerializer,
)
from smarter.apps.frontoffice.llmclient.tasks.queue import queue_deploy_custom_api
from smarter.lib import json, logging
from smarter.lib.django.http.client_errors import (
    CLIENT_ERROR_TYPES,
    REQUEST_DATA_ERROR_TYPES,
    client_error_message,
)
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import required

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])


###############################################################################
# base views
###############################################################################
class ViewBase(SmarterAdminAPIView):
    """
    The base class of the views of a single resource.

    Their ``GET`` responses are built from the models of :mod:`smarter.apps.frontoffice.llmclient.contract.models`,
    which the OpenAPI document of the Smarter API publishes.
    """

    # SmarterRequestMixin sets user, user_profile and account from the request,
    # which are immutable once set.


class ListViewBase(ContractListMixin, SmarterAdminListAPIView):
    """
    The base class of the views that return a list of resources.

    A subclass sets ``contract_model``, the model of :mod:`smarter.apps.frontoffice.llmclient.contract.models` that
    represents each row, or overrides ``item()`` if a row also depends on the request.
    """

    # SmarterRequestMixin sets user, user_profile and account from the request,
    # which are immutable once set.


###############################################################################
# LLMClient views
###############################################################################


class LLMClientView(ViewBase):
    """Read, change or delete an LLMClient, which the url identifies by its hashed id or by its primary key."""

    serializer_class = LLMClientSerializer
    llmclient: Optional[LLMClient] = None
    """The LLMClient, which :meth:`initial` finds."""

    hashed_id: Optional[str] = None
    """The hashed id in the url, or None if the url contains the primary key."""

    llmclient_id: Optional[int] = None
    """The LLMClient's primary key."""

    def get_queryset(self, *args, **kwargs):
        """
        Return a queryset of the view's LLMClient.

        :param args: Unused.
        :param kwargs: Unused.
        :returns: The LLMClient that :meth:`initial` found, as a queryset of one row.
        """
        llmclient = required(self.llmclient, "llmclient")
        return LLMClient.objects.filter(id=llmclient.id)

    def dispatch(self, request: HttpRequest, *args, **kwargs):
        """
        Move ``hashed_id`` from the url's arguments to the view, then dispatch the request.

        :param request: The request.
        :param args: The url's positional arguments.
        :param kwargs: The url's keyword arguments: ``hashed_id`` or ``llmclient_id``.
        :returns: The response.
        """
        self.hashed_id = kwargs.pop("hashed_id", None)
        return super().dispatch(request, *args, **kwargs)

    def initial(self, request: Request, *args, **kwargs):
        """
        Find the LLMClient, after DRF has authenticated the request and before the handler runs.

        The view's user profile, account and user become those of the LLMClient's owner.

        :param request: DRF's request.
        :param args: Passed to the superclass.
        :param kwargs: Passed to the superclass. ``llmclient_id`` is the LLMClient's primary key, if the url has no
            hashed id.
        :raises NotFound: If the hashed id is invalid.
        :raises Http404: If the LLMClient doesn't exist, or is hidden from the user.
        """
        super().initial(request, *args, **kwargs)
        if self.hashed_id:
            self.llmclient_id = LLMClient.id_from_hashed_id(self.hashed_id)
            if not self.llmclient_id:
                raise NotFound(f"No LLMClient has the hashed id {self.hashed_id}.")
        else:
            self.llmclient_id = kwargs.get("llmclient_id")

        if self.llmclient_id:
            self.llmclient = get_visible_or_404(LLMClient, request.user, pk=self.llmclient_id)
            if self.llmclient.user_profile and self._user_profile != self.llmclient.user_profile:
                self._user_profile = self.llmclient.user_profile
                self._account = self.llmclient.user_profile.account
                self._user = self.llmclient.user_profile.user
                logger.debug(
                    "reinitializing user, account, and user_profile from llmclient.user_profile: %s",
                    self.llmclient.user_profile,
                )
            logger.debug("%s %s", self.llmclient, self.user_profile)

    def get(self, request: Request, llmclient_id: Optional[int] = None):
        """
        Return the LLMClient as an :class:`~smarter.apps.frontoffice.llmclient.contract.models.LLMClientApiLLMClient`.

        :param request: The request.
        :param llmclient_id: The LLMClient's primary key. Unused, because :meth:`initial` has found the LLMClient.
        :returns: The LLMClient's JSON.
        :raises NotFound: If the url identifies no LLMClient.
        """
        if not self.llmclient:
            raise NotFound("LLMClient not found.")
        return Response(
            LLMClientApiLLMClient.from_model(self.llmclient, request.user).model_dump(mode="json"),
            status=HTTPStatus.OK,
        )

    def post(self, request: Request, *args, **kwargs):
        """
        Create an LLMClient from the request's data, and redirect to the request's url with the new id appended.

        :param request: The request, whose data is a JSON object of field values.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The redirect, ``400`` if the data is invalid, or ``500`` for any other error.
        """
        try:
            data = request.data
            if not isinstance(data, dict):
                raise TypeError(f"Expected a JSON dict in request body but received {type(data)}")
            llmclient = LLMClient.objects.create(**data)
        except REQUEST_DATA_ERROR_TYPES as e:
            message = client_error_message(e, "The request data is not valid.")
            return JsonResponse({"error": "Invalid request data", "exception": message}, status=HTTPStatus.BAD_REQUEST)
        # pylint: disable=broad-except
        except Exception:
            logger.error("failed", exc_info=True)
            return JsonResponse(
                {"error": "An unknown error occurred while creating the LLMClient."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )
        return HttpResponseRedirect(request.path_info + str(llmclient.id) + "/")  # type: ignore[return-value]

    def patch(self, request: Request, *args, llmclient_id: Optional[int] = None, **kwargs):
        """
        Set attributes of the LLMClient from the request's data, save it, and redirect to its url.

        A key that isn't an attribute of the LLMClient is ignored. Every other key is set, and the values are not
        validated against the model's fields before the LLMClient is saved.

        :param request: The request, whose data is a JSON object of attribute values.
        :param args: Unused.
        :param llmclient_id: The LLMClient's primary key. Unused, because :meth:`initial` has found the LLMClient.
        :param kwargs: Unused.
        :returns: The redirect, ``400`` if the data isn't a JSON object or is refused by the save, ``404`` if there is
            no LLMClient, or ``500`` for any other error.
        """
        llmclient: Optional[LLMClient] = None

        llmclient = self.llmclient
        if not llmclient:
            return HttpResponseNotFound("LLMClient not found")

        # parsing the body, and saving its values, both handle the client's data.
        try:
            request_data = request.data
            if not isinstance(request_data, dict):
                return JsonResponse(
                    {
                        "error": f"Invalid request data. Expected a JSON dict in request body but received {type(request_data)}"
                    },
                    status=HTTPStatus.BAD_REQUEST,
                )
            for key, value in request_data.items():
                if hasattr(llmclient, key):
                    setattr(llmclient, key, value)
            llmclient.save()
        except REQUEST_DATA_ERROR_TYPES as e:
            message = client_error_message(e, "The request data is not valid.")
            return JsonResponse({"error": message}, status=HTTPStatus.BAD_REQUEST)
        # pylint: disable=broad-except
        except Exception:
            logger.error("failed", exc_info=True)
            return JsonResponse(
                {"error": "An unknown error occurred while updating the LLMClient."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )

        return HttpResponseRedirect(request.path_info)

    def delete(self, request: Request, *args, llmclient_id: Optional[int] = None, **kwargs):
        """
        Delete the LLMClient, and redirect to the list.

        :param request: The request.
        :param args: Unused.
        :param llmclient_id: The LLMClient's primary key, or None if the url contains its hashed id.
        :param kwargs: Unused.
        :returns: The redirect, ``400`` if the delete is refused, e.g. because another resource refers to the LLMClient,
            or ``500`` for any other error.
        """
        llmclient: Optional[LLMClient]
        if llmclient_id and self.is_superuser():
            llmclient = get_object_or_404(LLMClient, pk=llmclient_id)
        else:
            llmclient = self.llmclient

        try:
            if llmclient:
                llmclient.delete()
        except CLIENT_ERROR_TYPES as e:
            logger.warning("refused: %s", e)
            message = client_error_message(e, "The resource could not be deleted.")
            return JsonResponse({"error": message}, status=HTTPStatus.BAD_REQUEST)
        # pylint: disable=broad-except
        except Exception:
            logger.error("failed", exc_info=True)
            return JsonResponse(
                {"error": "An unknown error occurred while deleting the LLMClient."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )

        plugins_path = request.path_info.rsplit("/", 2)[0]
        return HttpResponseRedirect(plugins_path)


class LLMClientListView(ListViewBase):
    """Return the LLMClients that the user may read."""

    serializer_class = LLMClientSerializer
    llmclients: Optional[QuerySet[LLMClient]]
    """The LLMClients that the user may read, which :meth:`dispatch` sets after a successful response."""

    def dispatch(self, request: HttpRequest, *args, **kwargs):
        """
        Dispatch the request and, if it succeeds, set :attr:`llmclients`.

        :param request: The request.
        :param args: The url's positional arguments.
        :param kwargs: The url's keyword arguments.
        :returns: The response.
        """
        response = super().dispatch(request, *args, **kwargs)
        if response.status_code > 299:
            return response
        self.llmclients = LLMClient.objects.with_read_permission_for(user=request.user)  # type: ignore[assignment]
        return response

    def get_queryset(self, *args, **kwargs):
        """
        Return the LLMClients that the user may read.

        :param args: Unused.
        :param kwargs: Unused.
        :returns: The LLMClients.
        """
        return LLMClient.objects.with_read_permission_for(user=self.user)  # type: ignore[return-value]

    def item(self, row):
        """
        Return the JSON of an LLMClient, whose ``canDelete`` depends on the user who sent the request.

        :param row: The LLMClient.
        :returns: The JSON of its :class:`~smarter.apps.frontoffice.llmclient.contract.models.LLMClientApiLLMClient`.
        """
        return LLMClientApiLLMClient.from_model(row, self.request.user).model_dump(mode="json")


class LLMClientDeployView(ViewBase):
    """Deploy an LLMClient of the user's account.

    No url leads to this view.
    """

    serializer_class = LLMClientSerializer

    def post(self, request: Request, llmclient_id: int):
        """
        Mark the LLMClient as deployed, and save it.

        The save sends the ``llmclient_deploy`` signal, whose receiver starts the deployment.

        :param request: The request.
        :param llmclient_id: The LLMClient's primary key.
        :returns: An empty JSON object, ``400`` if the save is refused, or ``500`` for any other error.
        :raises Http404: If the account has no such LLMClient, or it is hidden from the user.
        """
        llmclient = get_visible_or_404(
            LLMClient, self.request.user, pk=llmclient_id, user_profile__account=self.account
        )
        try:
            llmclient.deployed = True
            llmclient.save()
        except REQUEST_DATA_ERROR_TYPES as e:
            message = client_error_message(e, "The request data is not valid.")
            return JsonResponse({"error": "Invalid request data", "exception": message}, status=HTTPStatus.BAD_REQUEST)
        # pylint: disable=broad-except
        except Exception:
            logger.error("failed", exc_info=True)
            return JsonResponse(
                {"error": "An unknown error occurred while deploying the LLMClient."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )
        return JsonResponse({}, status=HTTPStatus.OK)


###############################################################################
# LLMClientPlugin views
###############################################################################
class LLMClientPluginView(ViewBase):
    """Read, add or remove a plugin of an LLMClient of the user's account."""

    serializer_class = LLMClientPluginSerializer

    def get(self, request: Request, llmclient_id: int, plugin_id: int):
        """
        Return a plugin as an :class:`~smarter.apps.frontoffice.llmclient.contract.models.LLMClientApiPlugin`.

        :param request: The request.
        :param llmclient_id: The LLMClient's primary key.
        :param plugin_id: The primary key of the :class:`~smarter.apps.frontoffice.llmclient.models.LLMClientPlugin`.
        :returns: The plugin's JSON.
        :raises Http404: If the account has no such LLMClient, or the LLMClient has no such plugin.
        """
        llmclient = get_visible_or_404(
            LLMClient, self.request.user, pk=llmclient_id, user_profile__account=self.account
        )
        plugin = get_object_or_404(LLMClientPlugin, pk=plugin_id, llmclient=llmclient)
        return Response(
            LLMClientApiPlugin.from_model(plugin, request.user).model_dump(mode="json"), status=HTTPStatus.OK
        )

    def post(self, request: Request, llmclient_id: int):
        """
        Create a plugin from the manifest in the request, and add it to the LLMClient.

        :param request: The request, whose data is passed to :meth:`LLMClientPlugin.load`.
        :param llmclient_id: The LLMClient's primary key.
        :returns: A redirect to the request's url with the new id appended, ``400`` if the manifest is invalid, or
            ``500`` for any other error.
        :raises Http404: If the account has no such LLMClient, or it is hidden from the user.
        """
        llmclient = get_visible_or_404(
            LLMClient, self.request.user, pk=llmclient_id, user_profile__account=self.account
        )
        try:
            data = request.data
            llmclient_plugin = LLMClientPlugin.load(llmclient, data)
        except REQUEST_DATA_ERROR_TYPES + (SAMPluginControllerError,) as e:
            message = client_error_message(e, "The request data is not valid.")
            return JsonResponse({"error": "Invalid request data", "exception": message}, status=HTTPStatus.BAD_REQUEST)
        # pylint: disable=broad-except
        except Exception:
            logger.error("failed", exc_info=True)
            return JsonResponse(
                {"error": "An unknown error occurred while creating the LLMClientPlugin."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )
        return HttpResponseRedirect(request.path_info + str(llmclient_plugin.id) + "/")  # type: ignore[return-value]

    def patch(self, request: Request, llmclient_id: int, plugin_id: int):
        """
        Load the plugin manifest in the request's body, and add its plugin to the LLMClient.

        :meth:`LLMClientPlugin.load` always creates a new row, so the row that ``plugin_id`` identifies is unchanged. If
        the manifest's plugin already belongs to the LLMClient, the response is ``400``.

        :param request: The request, whose body is the manifest as JSON.
        :param llmclient_id: The LLMClient's primary key.
        :param plugin_id: The primary key of an existing
            :class:`~smarter.apps.frontoffice.llmclient.models.LLMClientPlugin`.
        :returns: A redirect to the request's url, ``400`` if the body or the manifest is invalid, or ``500`` for any
            other error.
        :raises Http404: If the account has no such LLMClient, or the LLMClient has no such plugin.
        """
        llmclient = get_visible_or_404(
            LLMClient, self.request.user, pk=llmclient_id, user_profile__account=self.account
        )
        llmclient_plugin = get_object_or_404(LLMClientPlugin, pk=plugin_id, llmclient=llmclient)
        try:
            data = json.loads(request.body.decode("utf-8"))
            llmclient_plugin.load(llmclient, data)
        except json.JSONDecodeError:
            return JsonResponse({"error": "Invalid JSON data"}, status=HTTPStatus.BAD_REQUEST)
        except REQUEST_DATA_ERROR_TYPES + (SAMPluginControllerError,) as e:
            message = client_error_message(e, "The request data is not valid.")
            return JsonResponse({"error": "Invalid request data", "exception": message}, status=HTTPStatus.BAD_REQUEST)
        # pylint: disable=broad-except
        except Exception:
            logger.error("failed", exc_info=True)
            return JsonResponse(
                {"error": "An unknown error occurred while updating the LLMClientPlugin."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )
        return HttpResponseRedirect(request.path_info)

    def delete(self, request: Request, llmclient_id: int, plugin_id: int):
        """
        Remove a plugin from the LLMClient, and redirect to the list of its plugins.

        The plugin itself is kept.

        :param request: The request.
        :param llmclient_id: The LLMClient's primary key.
        :param plugin_id: The primary key of the :class:`~smarter.apps.frontoffice.llmclient.models.LLMClientPlugin`.
        :returns: The redirect, ``400`` if the delete is refused, or ``500`` for any other error.
        :raises Http404: If the account has no such LLMClient, or the LLMClient has no such plugin.
        """
        llmclient = get_visible_or_404(
            LLMClient, self.request.user, pk=llmclient_id, user_profile__account=self.account
        )
        llmclient_plugin = get_object_or_404(LLMClientPlugin, pk=plugin_id, llmclient=llmclient)
        try:
            llmclient_plugin.delete()
        except CLIENT_ERROR_TYPES as e:
            logger.warning("refused: %s", e)
            message = client_error_message(e, "The resource could not be deleted.")
            return JsonResponse({"error": message}, status=HTTPStatus.BAD_REQUEST)
        # pylint: disable=broad-except
        except Exception:
            logger.error("failed", exc_info=True)
            return JsonResponse(
                {"error": "An unknown error occurred while deleting the LLMClientPlugin."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )
        return HttpResponseRedirect(request.path_info.rsplit("/", 2)[0])


class LLMClientPluginListView(ListViewBase):
    """Return the plugins of an LLMClient of the user's account."""

    serializer_class = LLMClientPluginSerializer

    def get_queryset(self, *args, **kwargs):
        """
        Return the plugins of the LLMClient that the url's ``llmclient_id`` identifies.

        :param args: Unused.
        :param kwargs: Unused.
        :returns: The LLMClientPlugin rows.
        :raises Http404: If the account has no such LLMClient, or it is hidden from the user.
        """
        llmclient_id = self.kwargs.get("llmclient_id")
        llmclient = get_visible_or_404(
            LLMClient, self.request.user, pk=llmclient_id, user_profile__account=self.account
        )
        return LLMClientPlugin.objects.filter(llmclient=llmclient)

    def item(self, row):
        """
        Return the JSON of a plugin, whose ``canDelete`` depends on the user who sent the request.

        :param row: The LLMClientPlugin.
        :returns: The JSON of its :class:`~smarter.apps.frontoffice.llmclient.contract.models.LLMClientApiPlugin`.
        """
        return LLMClientApiPlugin.from_model(row, self.request.user).model_dump(mode="json")


###############################################################################
# LLMClientAPIKey views
###############################################################################


class LLMClientAPIKeyView(ViewBase):
    """
    Read, add or remove an API key of an LLMClient of the user's account.

    An LLMClient that has an active API key refuses anonymous prompts.
    """

    serializer_class = LLMClientAPIKeySerializer

    def get(self, request: Request, llmclient_id: int, apikey_id: int):
        """
        Return an API key as an :class:`~smarter.apps.frontoffice.llmclient.contract.models.LLMClientApiKey`.

        :param request: The request.
        :param llmclient_id: The LLMClient's primary key.
        :param apikey_id: The primary key of the :class:`~smarter.apps.frontoffice.llmclient.models.LLMClientAPIKey`.
        :returns: The API key's JSON.
        :raises Http404: If the account has no such LLMClient, or the LLMClient has no such API key.
        """
        llmclient = get_visible_or_404(
            LLMClient, self.request.user, pk=llmclient_id, user_profile__account=self.account
        )
        api_key = get_object_or_404(LLMClientAPIKey, pk=apikey_id, llmclient=llmclient)
        return Response(LLMClientApiKey.from_model(api_key).model_dump(mode="json"), status=HTTPStatus.OK)

    def post(self, request: Request, llmclient_id: int, apikey_id: Optional[int] = None):
        """
        Add an API key to the LLMClient, and redirect to the request's url with the new row's id appended.

        :param request: The request.
        :param llmclient_id: The LLMClient's primary key.
        :param apikey_id: The primary key of the :class:`~smarter.apps.core.drf.models.SmarterAuthToken`.
        :returns: The redirect, ``400`` if the row is refused, or ``500`` for any other error.
        :raises Http404: If the account has no such LLMClient, or the API key doesn't exist.
        """
        llmclient = get_visible_or_404(
            LLMClient, self.request.user, pk=llmclient_id, user_profile__account=self.account
        )
        api_key = get_object_or_404(SmarterAuthToken, pk=apikey_id)
        try:
            llmclient_api_key = LLMClientAPIKey.objects.create(llmclient=llmclient, api_key=api_key)
        except REQUEST_DATA_ERROR_TYPES as e:
            message = client_error_message(e, "The request data is not valid.")
            return JsonResponse({"error": "Invalid request data", "exception": message}, status=HTTPStatus.BAD_REQUEST)
        # pylint: disable=broad-except
        except Exception:
            logger.error("failed", exc_info=True)
            return JsonResponse(
                {"error": "An unknown error occurred while creating the LLMClientAPIKey."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )
        return HttpResponseRedirect(request.path_info + str(llmclient_api_key.id) + "/")  # type: ignore[return-value]

    def delete(self, request: Request, llmclient_id: int, apikey_id: int):
        """
        Remove an API key from the LLMClient, and redirect to the list of its API keys.

        The API key itself is kept.

        :param request: The request.
        :param llmclient_id: The LLMClient's primary key.
        :param apikey_id: The primary key of the :class:`~smarter.apps.frontoffice.llmclient.models.LLMClientAPIKey`.
        :returns: The redirect, ``400`` if the delete is refused, or ``500`` for any other error.
        :raises Http404: If the account has no such LLMClient, or the LLMClient has no such API key.
        """
        llmclient = get_visible_or_404(
            LLMClient, self.request.user, pk=llmclient_id, user_profile__account=self.account
        )
        llmclient_api_key = get_object_or_404(LLMClientAPIKey, pk=apikey_id, llmclient=llmclient)
        try:
            llmclient_api_key.delete()
        except CLIENT_ERROR_TYPES as e:
            logger.warning("refused: %s", e)
            message = client_error_message(e, "The resource could not be deleted.")
            return JsonResponse({"error": message}, status=HTTPStatus.BAD_REQUEST)
        # pylint: disable=broad-except
        except Exception:
            logger.error("failed", exc_info=True)
            return JsonResponse(
                {"error": "An unknown error occurred while deleting the LLMClientAPIKey."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )
        return HttpResponseRedirect(request.path_info.rsplit("/", 2)[0])


class LLMClientAPIKeyListView(ListViewBase):
    """Return the API keys of an LLMClient of the user's account."""

    serializer_class = LLMClientAPIKeySerializer
    contract_model = LLMClientApiKey

    def get_queryset(self, *args, **kwargs):
        """
        Return the API keys of the LLMClient that the url's ``llmclient_id`` identifies.

        :param args: Unused.
        :param kwargs: Unused.
        :returns: The LLMClientAPIKey rows, with their SmarterAuthTokens.
        :raises Http404: If the account has no such LLMClient, or it is hidden from the user.
        """
        llmclient_id = self.kwargs.get("llmclient_id")
        llmclient = get_visible_or_404(
            LLMClient, self.request.user, pk=llmclient_id, user_profile__account=self.account
        )
        return LLMClientAPIKey.objects.filter(llmclient=llmclient).select_related("api_key")


###############################################################################
# CustomDomain views
###############################################################################


class LLMClientCustomDomainView(ViewBase):
    """Read, attach or detach the custom domain of an LLMClient of the user's account."""

    serializer_class = CustomDomainSerializer

    def get(self, request: Request, llmclient_id: int, customdomain_id: int):
        """
        Return the custom domain of the LLMClient.

        :param request: The request.
        :param llmclient_id: The LLMClient's primary key.
        :param customdomain_id: The primary key of the CustomDomain.
        :returns: The JSON of its :class:`~smarter.apps.frontoffice.llmclient.contract.models.LLMClientApiCustomDomain`.
        :raises Http404: If the account has no such LLMClient, or the LLMClient doesn't use the domain.
        """
        llmclient = get_visible_or_404(
            LLMClient, self.request.user, pk=llmclient_id, user_profile__account=self.account
        )
        custom_domain = get_object_or_404(CustomDomain, pk=customdomain_id, llmclient=llmclient)
        return Response(
            LLMClientApiCustomDomain.from_model(custom_domain).model_dump(mode="json"), status=HTTPStatus.OK
        )

    def post(self, request: Request, llmclient_id: int, customdomain_id: int):
        """
        Attach a custom domain to the LLMClient, in place of any other.

        If the LLMClient is deployed and the domain is verified, the LLMClient is then deployed at its custom host too
        (:func:`~smarter.apps.frontoffice.llmclient.tasks.queue.queue_deploy_custom_api`).

        :param request: The request.
        :param llmclient_id: The LLMClient's primary key.
        :param customdomain_id: The primary key of the CustomDomain, which must belong to the same account.
        :returns: A redirect to the request's url, or ``409`` if another LLMClient uses the domain.
        :raises Http404: If the account has no such LLMClient or CustomDomain, or either is hidden from the user.
        """
        llmclient = get_visible_or_404(
            LLMClient, self.request.user, pk=llmclient_id, user_profile__account=self.account
        )
        # as for a Proxy, only the account's own custom domains, and no other user's private one.
        custom_domain = get_visible_or_404(
            CustomDomain, self.request.user, pk=customdomain_id, user_profile__account=self.account
        )
        # LLMClient.custom_domain is one-to-one, so a domain belongs to at most one LLMClient.
        if LLMClient.objects.filter(custom_domain=custom_domain).exclude(pk=llmclient.pk).exists():
            return JsonResponse(
                {"error": f"Custom domain {custom_domain.domain_name} is already used by another LLMClient."},
                status=HTTPStatus.CONFLICT,
            )
        llmclient.custom_domain = custom_domain
        llmclient.save(update_fields=["custom_domain"])
        # a deployed llmclient is served on its custom host once its custom domain is verified.
        queue_deploy_custom_api(llmclient)
        return HttpResponseRedirect(request.path_info)

    def delete(self, request: Request, llmclient_id: int, customdomain_id: int):
        """
        Detach the custom domain from the LLMClient, and redirect to the list of its custom domains.

        The domain itself is kept. ``LLMClient.custom_domain`` is ``on_delete=CASCADE``, so deleting the domain would
        delete the LLMClient too.

        :param request: The request.
        :param llmclient_id: The LLMClient's primary key.
        :param customdomain_id: The primary key of the CustomDomain.
        :returns: The redirect, or ``404`` if the LLMClient doesn't use the domain.
        :raises Http404: If the account has no such LLMClient, or it is hidden from the user.
        """
        llmclient = get_visible_or_404(
            LLMClient, self.request.user, pk=llmclient_id, user_profile__account=self.account
        )
        if llmclient.custom_domain_id != customdomain_id:  # type: ignore[attr-defined]
            return HttpResponseNotFound("Custom domain not found for this LLMClient")
        llmclient.custom_domain = None
        llmclient.save(update_fields=["custom_domain"])
        # these urls have no trailing slash, so the list url is the parent path.
        return HttpResponseRedirect(request.path_info.rsplit("/", 1)[0])


class LLMClientCustomDomainListView(ListViewBase):
    """Return the custom domain of an LLMClient of the user's account, as a list."""

    serializer_class = CustomDomainSerializer
    contract_model = LLMClientApiCustomDomain

    def get_queryset(self, *args, **kwargs):
        """
        Return the custom domain of the LLMClient that the url's ``llmclient_id`` identifies.

        :param args: Unused.
        :param kwargs: Unused.
        :returns: The CustomDomain, or no rows if the LLMClient has none.
        :raises Http404: If the account has no such LLMClient, or it is hidden from the user.
        """
        llmclient_id = self.kwargs.get("llmclient_id")
        llmclient = get_visible_or_404(
            LLMClient, self.request.user, pk=llmclient_id, user_profile__account=self.account
        )
        return CustomDomain.objects.filter(llmclient=llmclient)


###############################################################################
# LLMClientExtensions views
###############################################################################


class LLMClientExtensionsView(ViewBase):
    """Read or remove an Extension of an LLMClient of the user's account."""

    serializer_class = LLMClientExtensionsSerializer

    def get(self, request: Request, llmclient_id: int, extension_id: int):
        """
        Return an Extension as an :class:`~smarter.apps.frontoffice.llmclient.contract.models.LLMClientApiExtension`.

        :param request: The request.
        :param llmclient_id: The LLMClient's primary key.
        :param extension_id: The primary key of the
            :class:`~smarter.apps.frontoffice.llmclient.models.LLMClientExtensions` row.
        :returns: The Extension's JSON.
        :raises Http404: If the account has no such LLMClient, or the LLMClient has no such Extension.
        """
        llmclient = get_visible_or_404(
            LLMClient, self.request.user, pk=llmclient_id, user_profile__account=self.account
        )
        link = get_object_or_404(
            LLMClientExtensions.objects.select_related("extension"), pk=extension_id, llmclient=llmclient
        )
        return Response(LLMClientApiExtension.from_model(link).model_dump(mode="json"), status=HTTPStatus.OK)

    def delete(self, request: Request, llmclient_id: int, extension_id: int):
        """
        Remove an Extension from the LLMClient, and redirect to the LLMClient's url.

        The Extension itself is kept.

        :param request: The request.
        :param llmclient_id: The LLMClient's primary key.
        :param extension_id: The primary key of the
            :class:`~smarter.apps.frontoffice.llmclient.models.LLMClientExtensions` row.
        :returns: The redirect, ``400`` if the delete is refused, or ``500`` for any other error.
        :raises Http404: If the account has no such LLMClient, or the LLMClient has no such Extension.
        """
        llmclient = get_visible_or_404(
            LLMClient, self.request.user, pk=llmclient_id, user_profile__account=self.account
        )
        link = get_object_or_404(LLMClientExtensions, pk=extension_id, llmclient=llmclient)
        try:
            link.delete()
        except CLIENT_ERROR_TYPES as e:
            logger.warning("refused: %s", e)
            message = client_error_message(e, "The resource could not be deleted.")
            return JsonResponse({"error": message}, status=HTTPStatus.BAD_REQUEST)
        # pylint: disable=broad-except
        except Exception:
            logger.error("failed", exc_info=True)
            return JsonResponse(
                {"error": "An unknown error occurred while deleting the LLMClientExtensions."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )
        return HttpResponseRedirect(request.path_info.rsplit("/", 2)[0])


class LLMClientExtensionsListView(ListViewBase):
    """Return the Extensions of an LLMClient of the user's account."""

    serializer_class = LLMClientExtensionsSerializer
    contract_model = LLMClientApiExtension

    def get_queryset(self, *args, **kwargs):
        """
        Return the Extensions of the LLMClient that the url's ``llmclient_id`` identifies, sorted by slug.

        :param args: Unused.
        :param kwargs: Unused.
        :returns: The LLMClientExtensions rows, with their Extensions.
        :raises Http404: If the account has no such LLMClient, or it is hidden from the user.
        """
        llmclient_id = self.kwargs.get("llmclient_id")
        llmclient = get_visible_or_404(
            LLMClient, self.request.user, pk=llmclient_id, user_profile__account=self.account
        )
        return (
            LLMClientExtensions.objects.filter(llmclient=llmclient)
            .select_related("extension")
            .order_by("extension__slug")
        )
