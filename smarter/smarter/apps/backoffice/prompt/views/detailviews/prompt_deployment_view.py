"""
The api of the workbench's Deployment tab: the LLMClient's deployment page, and its API key.

:class:`LLMClientDeploymentView` returns what a browser sees at a deployed LLMClient's url
(:class:`smarter.apps.frontoffice.llmclient.views.endpoints.LLMClientEndpointsView`), whatever the
``llmclient_enable_endpoints_page`` waffle switch, and how to deploy an LLMClient that isn't deployed. Both show the
page of ``@smarter/llmclient-deployment``, whose contract is
:mod:`smarter.apps.frontoffice.llmclient.views.deployment_contract`.

The tab adds the LLMClient's owner. Its "Need to secure this url?" section manages the LLMClient's API key, with the
three other views of this module, which create a key, attach one, and detach it.
"""

from http import HTTPStatus
from typing import Optional

from django.http import HttpRequest, HttpResponse, JsonResponse
from pydantic import BaseModel, ValidationError

from smarter.apps.core.account.models import UserProfile, user_administers_account
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.frontoffice.llmclient.models import LLMClient, LLMClientAPIKey
from smarter.apps.frontoffice.llmclient.views.deployment_contract import (
    ApiKeyActionResponse,
    AttachApiKeyRequest,
    CreateApiKeyRequest,
    DeploymentApiKey,
    DeploymentApiKeys,
    DeploymentAttachedApiKey,
    DeploymentOwnership,
    ErrorCode,
    ErrorResponse,
    LLMClientDeploymentPage,
    NewApiKey,
)
from smarter.apps.frontoffice.llmclient.views.endpoints import deployment_page
from smarter.common.utils import to_snake_case
from smarter.lib import json, logging
from smarter.lib.django.shortcuts import reverse
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])

OWNERSHIP_DOCS_URL = "https://docs.smarter.sh/smarter-resources/account/models/metadata_with_ownership.html"
"""The docs page that explains who owns a Smarter resource, and who may read and change it."""


class DeploymentApiError(Exception):
    """
    An API key action that failed.

    :param code: The error's code, which the React app explains in the user's language.
    :param message: What went wrong, in English.
    :param status: The HTTP status of the response.
    """

    def __init__(self, code: ErrorCode, message: str, status: HTTPStatus = HTTPStatus.BAD_REQUEST):
        """
        Initialize the error.

        :param code: The error's code, which the React app explains in the user's language.
        :param message: What went wrong, in English.
        :param status: The HTTP status of the response.
        """
        super().__init__(message)
        self.code: ErrorCode = code
        self.message = message
        self.status = status


def readable_llmclient(request: HttpRequest, hashed_id: Optional[str]) -> Optional[LLMClient]:
    """
    Return the LLMClient of the url's hashed id, if the user may read it, fresh from the database.

    :param request: The request.
    :param hashed_id: The llmclient's hashed id.
    :returns: The llmclient, or None.
    """
    llmclient_id = LLMClient.id_from_hashed_id(hashed_id) if hashed_id else None
    if not llmclient_id:
        return None
    return LLMClient.objects.filter(pk=llmclient_id).with_read_permission_for(request.user).first()  # type: ignore[attr-defined]


def can_manage(request: HttpRequest, llmclient: LLMClient) -> bool:
    """
    Return whether the user may change the LLMClient, e.g. attach an API key to it.

    :param request: The request.
    :param llmclient: The LLMClient.
    :returns: True if the user has ownership permission for the LLMClient.
    """
    return LLMClient.objects.filter(pk=llmclient.pk).with_ownership_permission_for(request.user).exists()  # type: ignore[attr-defined]


def profile_in_llmclient_account(request: HttpRequest, llmclient: LLMClient) -> Optional[UserProfile]:
    """
    Return the user's profile in the LLMClient's account, in which an API key that they create acts.

    :param request: The request.
    :param llmclient: The llmclient.
    :returns: The profile, or None if the user doesn't belong to the account.
    """
    return UserProfile.objects.filter(user=request.user, account=llmclient.user_profile.account).first()


def can_create_api_keys(request: HttpRequest, llmclient: LLMClient) -> bool:
    """
    Return whether the user may create an API key in the LLMClient's account.

    :param request: The request.
    :param llmclient: The LLMClient.
    :returns: True if the user administers the account: staff, a superuser, or an administrator of that account. See
        :func:`smarter.apps.core.account.models.user_profile.user_administers_account`.
    """
    user_profile = profile_in_llmclient_account(request, llmclient)
    if user_profile is None:
        return False
    return user_administers_account(request.user, user_profile)


def manageable_api_keys(request: HttpRequest, llmclient: LLMClient):
    """
    Return the API keys of the LLMClient's account that the user may manage, newest first.

    :param request: The request.
    :param llmclient: The llmclient.
    :returns: The api keys.
    """
    return (
        SmarterAuthToken.objects.with_ownership_permission_for(request.user)  # type: ignore[attr-defined]
        .filter(user_profile__account=llmclient.user_profile.account)
        .order_by("-created")
    )


def api_keys_section(request: HttpRequest, llmclient: LLMClient, manage: bool) -> DeploymentApiKeys:
    """
    Return the page's API key section: the account's keys, the attached one, and what the user may do.

    :param request: The request.
    :param llmclient: The llmclient.
    :param manage: Whether the user may attach and detach api keys.
    :returns: The section.
    """
    # pylint: disable=C0415
    from smarter.apps.backoffice.prompt.api.web.urls import PromptApiWebReverseNames

    attached = LLMClientAPIKey.objects.filter(llmclient=llmclient).select_related("api_key").first()
    attached_key = attached.api_key if attached else None
    hashed_id = llmclient.hashed_id

    def url(name: str) -> str:
        """
        Return the url of one of the web console api's endpoints for this LLMClient.

        :param name: The endpoint's name, from ``PromptApiWebReverseNames``.
        :returns: The url.
        """
        return reverse(f"{PromptApiWebReverseNames.namespace}:{name}", kwargs={"hashed_id": hashed_id})

    return DeploymentApiKeys(
        api_keys=[
            DeploymentApiKey(
                key_id=api_key.key_id,
                name=api_key.name,
                description=api_key.description or "",
                is_active=api_key.is_active,
                owner=api_key.user.username,
                last_used_at=api_key.last_used_at,
                is_attached=attached_key is not None and api_key.pk == attached_key.pk,
            )
            for api_key in manageable_api_keys(request, llmclient).select_related("user")
        ],
        attached=(
            DeploymentAttachedApiKey(name=attached_key.name, is_active=attached_key.is_active) if attached_key else None
        ),
        can_manage=manage,
        can_create=can_create_api_keys(request, llmclient),
        create_url=url(PromptApiWebReverseNames.deployment_api_key_create_by_hashed_id),
        attach_url=url(PromptApiWebReverseNames.deployment_api_key_attach_by_hashed_id),
        detach_url=url(PromptApiWebReverseNames.deployment_api_key_detach_by_hashed_id),
    )


def ownership_section(llmclient: LLMClient, manage: bool) -> DeploymentOwnership:
    """
    Return who owns the LLMClient, and where a user who may not change it can clone it.

    The owner is in the workbench's tab only, never on the page at the deployed llmclient's url, which anyone can open.

    :param llmclient: The llmclient.
    :param manage: Whether the user has ownership permission for the llmclient: its owner, an admin of its account, or a
        superuser.
    :returns: The section.
    """
    # pylint: disable=C0415
    from smarter.apps.backoffice.prompt.urls import PromptReverseNames

    owner = llmclient.user_profile.user
    full_name = owner.get_full_name()
    return DeploymentOwnership(
        owner=f"{full_name} ({owner.username})" if full_name else owner.username,
        can_edit=manage,
        llmclient_list_url=reverse(PromptReverseNames.namespace, PromptReverseNames.listview),
        ownership_docs_url=OWNERSHIP_DOCS_URL,
    )


def workbench_page(request: HttpRequest, llmclient: LLMClient) -> LLMClientDeploymentPage:
    """
    Return the LLMClient's deployment page as the workbench shows it, with its owner and API keys.

    :param request: The request.
    :param llmclient: The llmclient.
    :returns: The page.
    """
    manage = can_manage(request, llmclient)
    return deployment_page(llmclient).model_copy(
        update={
            "mode": "workbench",
            "ownership": ownership_section(llmclient, manage),
            "api_keys": api_keys_section(request, llmclient, manage),
        }
    )


class LLMClientDeploymentView(SmarterAuthenticatedNeverCachedWebView):
    """
    Return an LLMClient's deployment page, as JSON, for the workbench's Deployment tab.

    The workbench fetches it when the tab is first opened, and renders it with the ``@smarter/llmclient-deployment``
    component. The data is :func:`workbench_page`. An LLMClient that isn't deployed gets the url that it will have, and
    the command that deploys it.

    The response is never cached, so that the tab shows a new deployment when the workbench is reloaded.

    .. code-block:: text

        GET /api/web/prompt/llm-clients/<str:hashed_id>/deployment/
    """

    http_method_names = ["get"]

    @property
    def formatted_class_name(self) -> str:
        """
        Return the view's name and id, formatted for messages.

        :returns: The name, with the module's path.
        """
        class_name = f"{__name__}.{LLMClientDeploymentView.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    def get(self, request: HttpRequest, *args, **kwargs) -> HttpResponse:
        """
        Return the page's data.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The url's keyword arguments: ``hashed_id``.
        :returns: An :class:`~smarter.apps.frontoffice.llmclient.views.deployment_contract.LLMClientDeploymentPage`, or
            ``404`` if there is no such LLMClient, or the user may not read it.
        """
        llmclient = readable_llmclient(request, kwargs.get("hashed_id"))
        if llmclient is None:
            logger.debug(
                "no llmclient %s for user %s",
                kwargs.get("hashed_id"),
                request.user.pk,
            )
            error = ErrorResponse(error="LLMClient not found.", code="not_found")
            return JsonResponse(error.to_json(), status=HTTPStatus.NOT_FOUND)
        logger.debug("deployment of %s", llmclient)
        return JsonResponse(workbench_page(request, llmclient).to_json())


class LLMClientDeploymentApiView(SmarterAuthenticatedNeverCachedWebView):
    """
    The base class of the views that manage the LLMClient's API key.

    A subclass implements :meth:`handle`, and sets :attr:`request_model` if the request has a body. The base class finds
    the LLMClient, parses the body, and answers with the page as it now is, an
    :class:`~smarter.apps.frontoffice.llmclient.views.deployment_contract.ApiKeyActionResponse`. A failure is an
    :class:`~smarter.apps.frontoffice.llmclient.views.deployment_contract.ErrorResponse`, whose code the React app
    explains in the user's language.

    The rules are those of the :class:`~smarter.apps.core.drf.manifest.brokers.auth_token.SAMAuthTokenBroker`, and of
    applying ``spec.apiKey``:

    - The keys are those of the LLMClient's account that the user may manage.
    - Attaching or detaching a key requires ownership of the LLMClient.
    - Creating a key requires a user who administers the account, and the key is the user's own. Its secret is in the
      response to that request only.
    """

    request_model: Optional[type[BaseModel]] = None
    """The Pydantic model of the request's body, or None for an action without one."""

    http_method_names = ["post"]

    @property
    def formatted_class_name(self) -> str:
        """
        Return the view's name and id, formatted for messages.

        :returns: The name, with the module's path.
        """
        return f"{self.formatted_text(__name__)}.{self.__class__.__name__}[{id(self)}]"

    def parse(self, request: HttpRequest) -> Optional[BaseModel]:
        """
        Validate the request's JSON body with :attr:`request_model`.

        :param request: The request.
        :returns: The body, or None if the action has none.
        :raises DeploymentApiError: If the body isn't valid.
        """
        if self.request_model is None:
            return None
        try:
            body = json.loads(request.body or b"{}")
            return self.request_model.model_validate(body if isinstance(body, dict) else {})
        except (json.JSONDecodeError, ValidationError) as e:
            raise DeploymentApiError("invalid_request", f"The request is not valid: {e}") from e

    def require_manage(self, request: HttpRequest, llmclient: LLMClient) -> None:
        """
        Require ownership of the LLMClient.

        :param request: The request.
        :param llmclient: The LLMClient.
        :raises DeploymentApiError: If the user may not change its API key.
        """
        if not can_manage(request, llmclient):
            raise DeploymentApiError(
                "not_owner",
                "Only the LLMClient's owner, or an account admin, can change its api key.",
                HTTPStatus.FORBIDDEN,
            )

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Carry out the action, and return the page as it now is.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The url's keyword arguments: ``hashed_id``.
        :returns: An ApiKeyActionResponse, or an ErrorResponse.
        """
        llmclient = readable_llmclient(request, kwargs.get("hashed_id"))
        try:
            if llmclient is None:
                raise DeploymentApiError("not_found", "LLMClient not found.", HTTPStatus.NOT_FOUND)
            new_api_key = self.handle(request, llmclient, self.parse(request))
        except DeploymentApiError as e:
            logger.debug("%s: %s", e.code, e.message)
            return JsonResponse(ErrorResponse(error=e.message, code=e.code).to_json(), status=e.status)
        response = ApiKeyActionResponse(page=workbench_page(request, llmclient), new_api_key=new_api_key)
        return JsonResponse(response.to_json())

    def handle(self, request: HttpRequest, llmclient: LLMClient, body: Optional[BaseModel]) -> Optional[NewApiKey]:
        """
        Carry out the action.

        Subclasses implement it.

        :param request: The request.
        :param llmclient: The LLMClient.
        :param body: The request's body, if it has one.
        :returns: The name and secret of a new API key, or None if the action creates none.
        :raises DeploymentApiError: If the action fails.
        """
        raise NotImplementedError


class LLMClientDeploymentApiKeyCreateView(LLMClientDeploymentApiView):
    """
    Create an API key for the user, who must administer the account, and attach it to the LLMClient if asked to.

    .. code-block:: text

        POST /api/web/prompt/llm-clients/<str:hashed_id>/deployment/api-keys/create/
        {"name": "my_site_chat", "description": "The chat on www.example.com", "attach": true}
    """

    request_model = CreateApiKeyRequest

    def handle(self, request: HttpRequest, llmclient: LLMClient, body: Optional[BaseModel]) -> Optional[NewApiKey]:
        """
        Create an account admin's api key in the LLMClient's account, and attach it if asked and allowed.

        :param request: The request.
        :param llmclient: The LLMClient of the url.
        :param body: The parsed request body.
        :returns: The new api key's name and its secret, which is shown only once.
        :raises DeploymentApiError: when the user is not in the LLMClient's account or doesn't administer it, or
            the name is invalid or already used.
        """
        assert isinstance(body, CreateApiKeyRequest)  # nosec B101: request_model is CreateApiKeyRequest.
        user_profile = profile_in_llmclient_account(request, llmclient)
        if user_profile is None:
            raise DeploymentApiError(
                "not_account_admin",
                "Only an admin of the LLMClient's account can create its api keys.",
                HTTPStatus.FORBIDDEN,
            )
        # the request's user, whom the profile, found by that user, carries as a User.
        user = user_profile.user
        if not user_administers_account(user, user_profile):
            raise DeploymentApiError("not_admin", "Only an account admin can create api keys.", HTTPStatus.FORBIDDEN)
        name = to_snake_case(body.name.strip())
        if not name or not SmarterValidator.is_valid_snake_case(name):
            raise DeploymentApiError("invalid_name", "Give the api key a name, in snake_case, e.g. my_site_chat.")
        if SmarterAuthToken.objects.filter(user=user, name=name).exists():
            raise DeploymentApiError("duplicate_name", f"You already have an api key named {name}.")
        attach = body.attach and can_manage(request, llmclient)
        api_key, secret = SmarterAuthToken.objects.create(
            user=user,
            user_profile=user_profile,
            name=name,
            description=body.description.strip()[:255] or None,
        )
        logger.info("user %s created api key %s", user.pk, api_key.name)
        if attach:
            LLMClientAPIKey.attach(llmclient, api_key)
            logger.info(
                "user %s attached api key %s to %s",
                user.pk,
                api_key.name,
                llmclient,
            )
        return NewApiKey(name=api_key.name, secret=secret)


class LLMClientDeploymentApiKeyAttachView(LLMClientDeploymentApiView):
    """
    Attach one of the account's API keys to the LLMClient, in place of any other.

    .. code-block:: text

        POST /api/web/prompt/llm-clients/<str:hashed_id>/deployment/api-keys/attach/
        {"keyId": "<uuid>"}
    """

    request_model = AttachApiKeyRequest

    def handle(self, request: HttpRequest, llmclient: LLMClient, body: Optional[BaseModel]) -> Optional[NewApiKey]:
        """
        Attach one of the api keys that the user may manage to the LLMClient.

        :param request: The request.
        :param llmclient: The LLMClient of the url.
        :param body: The parsed request body.
        :returns: None.
        :raises DeploymentApiError: when the user may not manage the LLMClient, or the api key is not found.
        """
        assert isinstance(body, AttachApiKeyRequest)  # nosec B101: request_model is AttachApiKeyRequest.
        self.require_manage(request, llmclient)
        api_key = manageable_api_keys(request, llmclient).filter(key_id=body.key_id).first()
        if api_key is None:
            raise DeploymentApiError("api_key_not_found", "That api key was not found.")
        LLMClientAPIKey.attach(llmclient, api_key)
        logger.info(
            "user %s attached api key %s to %s",
            request.user.pk,
            api_key.name,
            llmclient,
        )
        return None


class LLMClientDeploymentApiKeyDetachView(LLMClientDeploymentApiView):
    """
    Detach the LLMClient's API key, which makes its url public again.

    .. code-block:: text

        POST /api/web/prompt/llm-clients/<str:hashed_id>/deployment/api-keys/detach/
    """

    def handle(self, request: HttpRequest, llmclient: LLMClient, body: Optional[BaseModel]) -> Optional[NewApiKey]:
        """
        Detach the LLMClient's api key.

        :param request: The request.
        :param llmclient: The LLMClient of the url.
        :param body: Unused: this request has no body.
        :returns: None.
        :raises DeploymentApiError: when the user may not manage the LLMClient.
        """
        self.require_manage(request, llmclient)
        LLMClientAPIKey.detach(llmclient)
        logger.info("user %s detached the api key of %s", request.user.pk, llmclient)
        return None
