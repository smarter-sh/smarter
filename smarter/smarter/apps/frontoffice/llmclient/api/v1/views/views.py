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

from django.db import transaction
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

from smarter.apps.core.account.api.token_authentication_helpers import (
    SmarterAdminAPIView,
    SmarterAdminListAPIView,
)
from smarter.apps.core.account.views.shortcuts import get_visible_or_404
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.customdomain.serializers import CustomDomainSerializer
from smarter.apps.core.platform.api.contract import ContractListMixin
from smarter.apps.frontoffice.llmclient.contract.models import (
    LLMClientApiCustomDomain,
    LLMClientApiExtension,
    LLMClientApiKey,
    LLMClientApiLLMClient,
    LLMClientApiPlugin,
)
from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient import (
    SAMLLMClientBroker,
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
from smarter.lib import logging
from smarter.lib.django.http.client_errors import (
    CLIENT_ERROR_TYPES,
    REQUEST_DATA_ERROR_TYPES,
    client_error_message,
)
from smarter.lib.django.models import assign_editable_fields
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
                    "the view now acts as user_profile %s, the LLMClient's owner", self.llmclient.user_profile.pk
                )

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
        Create an LLMClient from the request's data, and redirect to its url.

        The LLMClient is validated, as it is when a manifest is applied. An invalid one is not created.

        :param request: The request, whose data is a JSON object of field values.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The redirect, ``400`` if the data is invalid, or ``500`` for any other error.
        """
        try:
            data = request.data
            if not isinstance(data, dict):
                raise TypeError(f"Expected a JSON dict in request body but received {type(data)}")
            with transaction.atomic():
                llmclient = LLMClient.objects.create(**data)
                # an invalid LLMClient raises a ValidationError, which rolls back its creation.
                llmclient.full_clean()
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
        # the request's url is that of another LLMClient, e.g. /api/v1/llm-clients/5/, so the new id replaces its id.
        list_path = request.path_info.rstrip("/").rsplit("/", 1)[0]
        return HttpResponseRedirect(f"{list_path}/{llmclient.pk}/")  # type: ignore[return-value]

    def patch(self, request: Request, *args, llmclient_id: Optional[int] = None, **kwargs):
        """
        Set fields of the LLMClient from the request's data, save it, and redirect to its url.

        Keys that are not editable fields are ignored: see :func:`~smarter.lib.django.models.assign_editable_fields`.
        The LLMClient is validated before it is saved, as it is when a manifest is applied.

        :param request: The request, whose data is a JSON object of field values.
        :param args: Unused.
        :param llmclient_id: The LLMClient's primary key. Unused, because :meth:`initial` has found the LLMClient.
        :param kwargs: Unused.
        :returns: The redirect, ``400`` if the data isn't a JSON object or is not valid, ``404`` if there is no
            LLMClient, or ``500`` for any other error.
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
            assign_editable_fields(llmclient, request_data)
            llmclient.full_clean()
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

        if llmclient and SAMLLMClientBroker.has_dependents(llmclient):
            return JsonResponse(
                {"error": f"LLMClient {llmclient.name} can't be deleted, because other resources use it."},
                status=HTTPStatus.BAD_REQUEST,
            )
        try:
            if llmclient:
                llmclient.delete()
        except CLIENT_ERROR_TYPES as e:
            logger.warning("refused: %s", type(e).__name__)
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


###############################################################################
# LLMClientPlugin views
###############################################################################
class LLMClientPluginView(ViewBase):
    """
    Read or remove a plugin of an LLMClient of the user's account.

    The manifest adds plugins, in ``spec.plugins``.
    """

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
            logger.warning("refused: %s", type(e).__name__)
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
    Read or remove an API key of an LLMClient of the user's account.

    The manifest attaches the key, in ``spec.apiKey``. An LLMClient that has an active API key refuses every other key.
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
            LLMClientAPIKey.attachments_changed(llmclient)
        except CLIENT_ERROR_TYPES as e:
            logger.warning("refused: %s", type(e).__name__)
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

        If the LLMClient is deployed and the domain is verified, the save also queues its deployment on its custom host
        (:func:`~smarter.apps.frontoffice.llmclient.receivers.serve_llmclient_on_its_custom_host`).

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
        return HttpResponseRedirect(request.path_info)

    def delete(self, request: Request, llmclient_id: int, customdomain_id: int):
        """
        Detach the custom domain from the LLMClient, and redirect to the list of its custom domains.

        The LLMClient is no longer served on its custom host, whose DNS record and ingress are deleted.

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
        Remove an Extension from the LLMClient, and redirect to the list of its Extensions.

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
            logger.warning("refused: %s", type(e).__name__)
            message = client_error_message(e, "The resource could not be deleted.")
            return JsonResponse({"error": message}, status=HTTPStatus.BAD_REQUEST)
        # pylint: disable=broad-except
        except Exception:
            logger.error("failed", exc_info=True)
            return JsonResponse(
                {"error": "An unknown error occurred while deleting the LLMClientExtensions."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )
        # these urls have no trailing slash, so the list url is the parent path.
        return HttpResponseRedirect(request.path_info.rsplit("/", 1)[0])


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
