# pylint: disable=W0613
"""
The api of the dashboard's My Resources widget: how many resources of each kind the user has, with links to their lists.

:class:`MyResourcesView` returns the counts. Each comes from a function of its own, e.g. :func:`get_plugins`, which
other code calls too. Every count is cached, for the ``@cache_results`` decorator's default time, because the dashboard
is the page that users open most.

The functions differ in what they count: most count the resources that the user owns, and some also those that are
shared with them. Each one's docstring says which.
"""

from http import HTTPStatus
from typing import Optional

from cache_results import cache_results
from django.db.models import Q
from django.http import HttpRequest, JsonResponse

from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.guardrail.urls import GuardrailReverseNames
from smarter.apps.backoffice.llmhost.models import LLMHost
from smarter.apps.backoffice.llmhost.urls import LLMHostReverseNames
from smarter.apps.backoffice.llmtool.extension.urls import ExtensionReverseNames
from smarter.apps.backoffice.llmtool.models import (
    Extension,
    PluginMeta,
)
from smarter.apps.backoffice.llmtool.urls import PluginReverseNames
from smarter.apps.backoffice.mcpclient.caching import (
    get_cached_mcpclients_available_to_user_profile,
    invalidate_cached_mcpclients_available_to_user_profile,
)
from smarter.apps.backoffice.mcpclient.urls import MCPClientReverseNames
from smarter.apps.backoffice.prompt.urls import PromptReverseNames
from smarter.apps.backoffice.prompt.views.listview.api import PENDING_FILTER
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.urls import ProviderReverseNames
from smarter.apps.backoffice.vectorstore.models import VectorstoreMeta
from smarter.apps.backoffice.vectorstore.urls import VectorstoreReverseNames
from smarter.apps.core.account.models import (
    UserProfile,
    get_resolved_user,
)
from smarter.apps.core.account.views.base import SmarterAuthenticatedWebView
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.customdomain.urls import CustomDomainReverseNames
from smarter.apps.core.platform.sam.apps import reverse_if_enabled
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.urls import SecretReverseNames
from smarter.apps.frontoffice.llmclient.models import LLMClient, LLMClientAPIKey
from smarter.common.utils.decorators import snake_case
from smarter.lib import logging
from smarter.lib.django.shortcuts import reverse

logger = logging.getSmarterLogger(__name__)

EXTENSIONS_DOCS_URL = (
    "https://docs.smarter.sh/smarter-platform/system-administration/llm-providers-and-extensions/extensions.html"
)
"""The documentation of extensions, to which the widget links for a user who may not open the Extensions page."""


def get_pending_deployments(invalidate: bool = False, user_profile: Optional[UserProfile] = None) -> int:
    """
    Return the number of LLMClients that the user has permission to manage, and that aren't deployed.

    :param invalidate: Whether to clear the cached count first.
    :param user_profile: The user's profile. Without it, the count is 0, and a warning is logged.
    :returns: The number of LLMClients.
    """

    @cache_results()
    def _get_pending_deployments(user_profile_id: int) -> int:
        """
        Count the LLMClients that aren't deployed, among those that the user may manage.

        The result is cached.

        :param user_profile_id: The id of the user's profile, which is the cache key.
        :returns: The number of LLMClients.
        """
        logger.debug(
            "called with invalidate=%s for user_profile_id=%s",
            invalidate,
            user_profile,
        )
        retval = LLMClient.objects.filter(deployed=False).with_ownership_permission_for(user=user_profile.user).count() or 0  # type: ignore
        logger.debug("retrieved and cached pending deployments count: %s", retval)
        return retval

    if not user_profile:
        logger.warning("called without user_profile. Returning None.")
        return 0
    if invalidate and user_profile:
        _get_pending_deployments.invalidate(user_profile.id)  # type: ignore

    return _get_pending_deployments(user_profile.id)  # type: ignore


def get_llmclients(invalidate: bool = False, user_profile: Optional[UserProfile] = None) -> int:
    """
    Return the number of LLMClients of the user, deployed or not.

    :param invalidate: Whether to clear the cached LLMClients first.
    :param user_profile: The user's profile. Without it, the count is 0, and a warning is logged.
    :returns: The number of LLMClients: see
        :meth:`LLMClient.get_cached_objects() <smarter.apps.frontoffice.llmclient.models.LLMClient.get_cached_objects>`.
    """
    if not user_profile:
        logger.warning("called without user_profile. Returning None.")
        return 0

    llmclients = LLMClient.get_cached_objects(invalidate=invalidate, user_profile=user_profile)
    return len(llmclients)


def get_plugins(invalidate: bool = False, user_profile: Optional[UserProfile] = None) -> int:
    """
    Return the number of plugins that are available to the user.

    They are the user's own, those of their account's administrator, and Smarter's built-in ones.

    :param invalidate: Whether to clear the cached plugins first.
    :param user_profile: The user's profile. Without it, the count is 0, and a warning is logged.
    :returns: The number of plugins.
    """
    if not user_profile:
        logger.warning("called without user_profile. Returning None.")
        return 0
    retval = PluginMeta.get_cached_plugins_for_user_profile_id(invalidate=invalidate, user_profile_id=user_profile.id)  # type: ignore
    return len(retval)


def get_api_keys(invalidate: bool = False, user_profile: Optional[UserProfile] = None) -> int:
    """
    Return the number of API keys that are attached to the LLMClients that the user owns.

    :param invalidate: Whether to clear the cached count first.
    :param user_profile: The user's profile. Without it, the count is 0, and a warning is logged.
    :returns: The number of keys. A key that is attached to two LLMClients is counted twice.
    """

    @cache_results()
    def _get_api_keys(user_profile_id: int) -> int:
        """
        Count the API keys that are attached to the user's LLMClients.

        The result is cached.

        :param user_profile_id: The id of the user's profile.
        :returns: The number of API keys.
        """
        logger.debug(
            "called with invalidate=%s for user_profile_id=%s",
            invalidate,
            user_profile,
        )
        retval = LLMClientAPIKey.objects.filter(llmclient__user_profile__id=user_profile_id).count() or 0
        logger.debug("retrieved and cached API keys count: %s", retval)
        return retval

    if not user_profile:
        logger.warning("called without user_profile. Returning None.")
        return 0

    if invalidate and user_profile:
        _get_api_keys.invalidate(user_profile.id)  # type: ignore

    return _get_api_keys(user_profile.id)  # type: ignore


def get_custom_domains(invalidate: bool = False, user_profile: Optional[UserProfile] = None) -> int:
    """
    Return the number of Custom Domains that the user owns.

    :param invalidate: Whether to clear the cached count first.
    :param user_profile: The user's profile. Without it, the count is 0, and a warning is logged.
    :returns: The number of Custom Domains.
    """

    @cache_results()
    def _get_custom_domains(user_profile_id: int) -> int:
        """
        Count the user's Custom Domains.

        The result is cached.

        :param user_profile_id: The id of the user's profile.
        :returns: The number of Custom Domains.
        """
        logger.debug(
            "called with invalidate=%s for user_profile_id=%s",
            invalidate,
            user_profile,
        )
        retval = CustomDomain.objects.filter(user_profile__id=user_profile_id).count() or 0
        logger.debug("retrieved and cached custom domains count: %s", retval)
        return retval

    if not user_profile:
        logger.warning("called without user_profile. Returning None.")
        return 0

    if invalidate and user_profile:
        _get_custom_domains.invalidate(user_profile.id)  # type: ignore

    return _get_custom_domains(user_profile.id)  # type: ignore


def get_mcpclients(invalidate: bool = False, user_profile: Optional[UserProfile] = None) -> int:
    """
    Return the number of MCPClients that the user owns, or that are shared with them.

    :param invalidate: Whether to clear the cached MCPClients first.
    :param user_profile: The user's profile. Without it, the count is 0, and a warning is logged.
    :returns: The number of MCPClients.
    """
    if not user_profile:
        logger.warning("called without user_profile. Returning 0.")
        return 0

    if invalidate:
        invalidate_cached_mcpclients_available_to_user_profile(user_profile=user_profile)
    retval = get_cached_mcpclients_available_to_user_profile(user_profile=user_profile).count()
    logger.debug("retrieved and cached MCPClients count: %s", retval)
    return retval


def get_secrets(invalidate: bool = False, user_profile: Optional[UserProfile] = None) -> int:
    """
    Return the number of Secrets that the user owns.

    :param invalidate: Whether to clear the cached Secrets first.
    :param user_profile: The user's profile. Without it, the count is 0, and a warning is logged.
    :returns: The number of Secrets.
    """
    if not user_profile:
        logger.warning("called without user_profile. Returning None.")
        return 0

    return Secret.get_cached_objects(invalidate=invalidate, user_profile=user_profile).count()


def get_providers(invalidate: bool = False, user_profile: Optional[UserProfile] = None) -> int:
    """
    Return the number of Providers that are available to the user, Smarter's built-in ones included.

    :param invalidate: Whether to clear the cached Providers first.
    :param user_profile: The user's profile. Without it, the count is 0, and a warning is logged.
    :returns: The number of Providers.
    """
    if not user_profile:
        logger.warning("called without user_profile. Returning 0.")
        return 0

    retval = Provider.get_cached_providers_for_user(invalidate=invalidate, user=user_profile.user) or []
    return len(retval)


def get_guardrails(invalidate: bool = False, user_profile: Optional[UserProfile] = None) -> int:
    """
    Return the number of Guardrails that the user owns.

    :param invalidate: Whether to clear the cached Guardrails first.
    :param user_profile: The user's profile. Without it, the count is 0, and a warning is logged.
    :returns: The number of Guardrails.
    """
    if not user_profile:
        logger.warning("called without user_profile. Returning 0.")
        return 0

    return Guardrail.get_cached_objects(invalidate=invalidate, user_profile=user_profile).count()


def get_vectorstores(invalidate: bool = False, user_profile: Optional[UserProfile] = None) -> int:
    """
    Return the number of vectorstores that the user owns.

    :param invalidate: Whether to clear the cached vectorstores first.
    :param user_profile: The user's profile. Without it, the count is 0, and a warning is logged.
    :returns: The number of vectorstores.
    """
    if not user_profile:
        logger.warning("called without user_profile. Returning 0.")
        return 0

    return VectorstoreMeta.get_cached_objects(invalidate=invalidate, user_profile=user_profile).count()


def get_llmhosts(invalidate: bool = False, user_profile: Optional[UserProfile] = None) -> int:
    """
    Return the number of LLMHosts that the user owns.

    :param invalidate: Whether to clear the cached LLMHosts first.
    :param user_profile: The user's profile. Without it, the count is 0, and a warning is logged.
    :returns: The number of LLMHosts.
    """
    if not user_profile:
        logger.warning("called without user_profile. Returning 0.")
        return 0

    return LLMHost.get_cached_objects(invalidate=invalidate, user_profile=user_profile).count()


def get_extensions(invalidate: bool = False, user_profile: Optional[UserProfile] = None) -> int:
    """
    Return the number of enabled extensions that the user's account may use.

    An extension is available to every account, or to those that it names: see
    :meth:`smarter.apps.backoffice.llmtool.models.Extension.is_available_to`.

    :param invalidate: Whether to clear the cached count first.
    :param user_profile: The user's profile. Without it, the count is 0, and a warning is logged.
    :returns: The number of extensions.
    """

    @cache_results()
    def _get_extensions(account_id: int) -> int:
        """
        Count the enabled extensions that are open to every account, or to this one.

        The result is cached.

        :param account_id: The id of the account.
        :returns: The number of extensions.
        """
        retval = (
            Extension.objects.filter(enabled=True)
            .filter(Q(all_accounts=True) | Q(accounts__id=account_id))
            .distinct()
            .count()
        )
        logger.debug("retrieved and cached extensions count: %s", retval)
        return retval

    if not user_profile:
        logger.warning("called without user_profile. Returning 0.")
        return 0

    if invalidate:
        _get_extensions.invalidate(user_profile.account_id)  # type: ignore

    return _get_extensions(user_profile.account_id)  # type: ignore


# pylint: disable=W0613
class MyResourcesView(SmarterAuthenticatedWebView):
    """
    The dashboard's My Resources widget: the counts of the user's resources, and the urls of their lists.

    The url of a list is null while its app is disabled: see
    :func:`~smarter.apps.core.platform.sam.apps.reverse_if_enabled`.
    """

    @property
    def formatted_class_name(self) -> str:
        """Return the view's class name, as log and error messages show it."""
        class_name = f"{__name__}.{MyResourcesView.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the counts and list urls of the user's resources, from the cache.

        :param request: The request.
        :returns: The resources, as JSON.
        """
        user = get_resolved_user(request.user)
        if user is None:
            return JsonResponse({"error": "Not signed in."}, status=HTTPStatus.UNAUTHORIZED)
        user_profile = UserProfile.get_cached_object(user=user)  # type: ignore

        # user_profile_id is unused, but makes the cache key unique to the user.
        @cache_results()
        @snake_case()
        def _get_resources(user_profile_id: int) -> dict[str, object]:
            """
            Count the user's resources of each kind, and add the urls of their lists.

            The result is cached.

            :param user_profile_id: The id of the user's profile, which the function reads only as its cache key.
            :returns: The counts, e.g. ``plugins_qty``, and the urls, e.g. ``plugins_url``.
            """
            retval = {
                "pending_deployments": get_pending_deployments(user_profile=user_profile),
                "llmclients_qty": get_llmclients(user_profile=user_profile),
                "llmclients_url": reverse(PromptReverseNames.namespace, PromptReverseNames.listview),
                # the LLMClient list, narrowed to those that pending_deployments counts.
                "pending_deployments_url": (
                    reverse(PromptReverseNames.namespace, PromptReverseNames.listview) + f"?filter={PENDING_FILTER}"
                ),
                "plugins_qty": get_plugins(user_profile=user_profile),
                "plugins_url": reverse_if_enabled(
                    "app_llmtool_enable", PluginReverseNames.namespace, PluginReverseNames.listview
                ),
                "mcpclients_qty": get_mcpclients(user_profile=user_profile),
                "mcpclients_url": reverse_if_enabled(
                    "app_mcpclient_enable", MCPClientReverseNames.namespace, MCPClientReverseNames.listview
                ),
                "providers_qty": get_providers(user_profile=user_profile),
                "providers_url": reverse_if_enabled(
                    "app_provider_enable", ProviderReverseNames.namespace, ProviderReverseNames.listview
                ),
                "guardrails_qty": get_guardrails(user_profile=user_profile),
                "guardrails_url": reverse_if_enabled(
                    "app_guardrail_enable", GuardrailReverseNames.namespace, GuardrailReverseNames.listview
                ),
                "secrets_qty": get_secrets(user_profile=user_profile),
                "secrets_url": reverse_if_enabled(
                    "app_secret_enable", SecretReverseNames.namespace, SecretReverseNames.listview
                ),
                "vectorstores_qty": get_vectorstores(user_profile=user_profile),
                "vectorstores_url": reverse_if_enabled(
                    "app_vectorstore_enable", VectorstoreReverseNames.namespace, VectorstoreReverseNames.listview
                ),
                "custom_domains_qty": get_custom_domains(user_profile=user_profile),
                "custom_domains_url": reverse_if_enabled(
                    "app_customdomain_enable",
                    CustomDomainReverseNames.namespace,
                    CustomDomainReverseNames.listview,
                ),
                "llmhosts_qty": get_llmhosts(user_profile=user_profile),
                "llmhosts_url": reverse_if_enabled(
                    "app_llmhost_enable", LLMHostReverseNames.namespace, LLMHostReverseNames.listview
                ),
                "extensions_qty": get_extensions(user_profile=user_profile),
                # only superusers may open the console's Extensions page.
                "extensions_url": (
                    reverse_if_enabled(
                        "app_llmtool_enable", ExtensionReverseNames.namespace, ExtensionReverseNames.listview
                    )
                    if user.is_superuser
                    else EXTENSIONS_DOCS_URL
                ),
            }
            logger.debug("cached context %s", logging.SmarterFormattedText.json(retval))
            return retval

        retval = _get_resources(user_profile.id)  # type: ignore[union-attr]
        logger.debug("called")
        return JsonResponse(retval, status=HTTPStatus.OK)
