"""The LLMClientHelper, which resolves a request to the LLMClient that it is for."""

from functools import cached_property
from typing import Optional
from urllib.parse import ParseResult

from django.http import HttpRequest

from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.core.account.membership import account_number_from_url
from smarter.apps.core.account.mixins.request import SmarterRequestMixin
from smarter.apps.core.account.models import Account
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .llmclient import LLMClient
from .llmclient_api_key import LLMClientAPIKey
from .llmclient_plugin import LLMClientPlugin
from .llmclient_requests import LLMClientRequests

llmclient_helper_logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_HELPER_LOGGING]
)


class LLMClientHelper(SmarterRequestMixin):
    """
    Resolves a request's URL to an LLMClient, and provides the LLMClient's properties to the views that serve it.

    The prompt API's base view and Smarter Chat's configuration view create one for each request. Code that needs only
    the LLMClient calls :func:`~smarter.apps.frontoffice.llmclient.models.get_cached_llmclient_by_request`, which caches
    the result.

    The URL identifies the LLMClient in one of these ways, which
    :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin` recognizes:

    - By host, for a deployed LLMClient: ``https://example-username.3141-5926-5359.alpha.api.example.com/config/``. The
      first label is the LLMClient's :attr:`~LLMClient.rfc1034_compliant_name`, here that of ``example``, owned by
      ``username``.
    - By id: ``https://alpha.platform.example.com/api/v1/llm-clients/<id or hashed_id>/prompt/``, or
      ``https://alpha.platform.example.com/workbench/llm-clients/<hashed_id>/prompt/``.
    - By name, among the user's own: ``https://alpha.platform.example.com/api/v1/cli/prompt/example/``.

    .. code-block:: python

        helper = LLMClientHelper(request)
        if helper.ready:
            print(helper.llmclient.url)
    """

    __slots__ = (
        "_llmclient",
        "_llmclient_custom_domain",
        "_llmclient_requests",
        "_llmclient_id",
        "_name",
        "_is_llmclienthelper_ready",
    )

    def __init__(self, request: Optional[HttpRequest], *args, **kwargs):
        """
        Resolve the request to an LLMClient.

        A request that isn't for an LLMClient, or for which none is found, isn't an error: :attr:`ready` is False.

        :param request: The request, or None, e.g. outside a request.
        :param args: Passed to the base class.
        :param kwargs: The values that the caller already knows: ``llmclient``, ``llmclient_id``, ``name``,
            ``llmclient_custom_domain`` and ``llmclient_requests``. All of them, along with any others, e.g.
            ``user_profile``, are passed to the base class.
        :raises LLMClient.DoesNotExist: If the request or ``llmclient_id`` contains the id of an LLMClient that doesn't
            exist.
        """
        self._is_llmclienthelper_ready: bool = False

        self._llmclient: Optional[LLMClient] = kwargs.get("llmclient")
        self._llmclient_id: Optional[int] = kwargs.get("llmclient_id")
        self._name: Optional[str] = kwargs.get("name")

        self._llmclient_custom_domain: Optional[CustomDomain] = kwargs.get("llmclient_custom_domain")
        self._llmclient_requests: Optional[LLMClientRequests] = kwargs.get("llmclient_requests")

        # initializations that depend on the superclass
        super().__init__(request, *args, **kwargs)
        self._llmclient_id = self._llmclient_id or self.smarter_request_llmclient_id
        self._name = self._name or self.smarter_request_llmclient_name

        if self.is_llmclient:
            # A deployed LLMClient's host names exactly one LLMClient, whoever calls it, and its
            # resolution is cached for every caller (see get_cached_llmclient_by_request). So the
            # host's label is matched first. The name parsed from the url would be wrong for it: it
            # drops everything after the label's first hyphen, so smarter-developer would find the
            # caller's LLMClient named smarter.
            if not isinstance(self._llmclient, LLMClient) and self.is_llmclient_named_url:
                llmclient = self.llmclient_from_host_label()
                if isinstance(llmclient, LLMClient):
                    self.llmclient = llmclient

            if not isinstance(self.llmclient, LLMClient):
                if self.user_profile and self._name:
                    try:
                        self.llmclient = LLMClient.get_cached_object(name=self._name, user_profile=self.user_profile)
                    except LLMClient.DoesNotExist:
                        llmclient_helper_logger.warning(
                            "could not find LLMClient with name=%s and user_profile=%s",
                            self._name,
                            self.user_profile,
                        )

            if not isinstance(self._llmclient, LLMClient):
                llmclient_helper_logger.warning(
                    "did not find a LLMClient for url=%s, name=%s, llmclient_id=%s, user_profile=%s",
                    self.url,
                    self.name,
                    self.llmclient_id,
                    self.user_profile,
                )

        # a helper that finds no LLMClient is a lookup that found nothing, e.g. the security middleware asking
        # whether a scanner's /wp-json/ on an LLMClient's host is the LLMClient's. The caller decides whether that
        # is an error.
        if not self.ready:
            llmclient_helper_logger.debug(
                "is %s - %s - %s",
                self.llmclienthelper_ready_state,
                self.llmclient if self.llmclient else "LLMClient not initialized",
                self.user_profile if self.user_profile else "UserProfile not initialized",
            )

    def __str__(self) -> str:
        """Return the LLMClient's string form, or ``undefined`` if there is no LLMClient."""
        return str(self.llmclient) if self._llmclient else "undefined"

    @cached_property
    def formatted_class_name(self) -> str:
        """
        The module, class and identity of the instance, in color, for error messages.

        :returns: The text, e.g. ``smarter.apps.frontoffice.llmclient.models.llmclient_helper.LLMClientHelper()[4401]``,
            enclosed in ANSI escape sequences.
        """
        class_name = f"{__name__}.{LLMClientHelper.__name__}()[{id(self)}]"
        return self.formatted_text(class_name)

    @cached_property
    def account(self) -> Optional[Account]:
        """
        The account that the URL's account number identifies, or else the account of the request's user.

        A deployed LLMClient's host contains the account number, e.g. ``example.3141-5926-5359.api.localhost:9357``.

        :returns: The account, or None if neither is known.
        :raises Account.DoesNotExist: If there is no account with the URL's account number.
        """
        account_number = account_number_from_url(url=self.url)
        if account_number:
            return Account.get_cached_object(account_number=account_number)

        # from the super()
        return self._account

    @property
    def llmclient_id(self) -> Optional[int]:
        """
        The LLMClient's id.

        It is the first of these that is available: the id that is already known, that of the LLMClient, the id in the
        URL, or that of the user's LLMClient named :attr:`llmclient_name`.

        :returns: The id, or None if there is no LLMClient.
        """
        # check for a value passed in
        if self._llmclient_id:
            return self._llmclient_id

        # check for an llmclient object
        if self._llmclient:
            self._llmclient_id = self._llmclient.id
            return self._llmclient_id

        # check SmarterRequestMixin for an llmclient_id derived from the  url
        self._llmclient_id = super().smarter_request_llmclient_id
        if self._llmclient_id:
            return self._llmclient_id

        if self.llmclient_name and self.user_profile:
            try:
                self.llmclient = LLMClient.get_cached_object(name=self.llmclient_name, user_profile=self.user_profile)
            except LLMClient.DoesNotExist:
                return None
            return self._llmclient_id

        return self._llmclient_id

    @llmclient_id.setter
    def llmclient_id(self, llmclient_id: int):
        """
        Load the LLMClient with an id, which must belong to :attr:`account`.

        :param llmclient_id: The LLMClient's id.
        :raises SmarterValueError: If the LLMClient belongs to another account.
        :raises LLMClient.DoesNotExist: If there is no LLMClient with the id.
        """
        self._llmclient_id = llmclient_id
        llmclient = LLMClient.get_cached_object(pk=llmclient_id)
        if llmclient and llmclient.user_profile.cached_account != self.account:
            raise SmarterValueError(
                "LLMClientHelper.llmclient_id setter: LLMClient's Account does not match self.account"
            )
        self.llmclient = llmclient

    def llmclient_from_host_label(self) -> Optional[LLMClient]:
        """
        Return the LLMClient that the first label of the URL's host identifies, among those of the URL's account.

        The label is an LLMClient's :attr:`~LLMClient.rfc1034_compliant_name`, e.g. ``stackademy-sql`` for the account
        administrator's ``stackademy_sql``, or ``example-username`` for the ``example`` of ``username``. It can't be
        separated into a name and a username, because both can contain hyphens, so it is compared with that of each
        LLMClient of the account.

        :returns: The LLMClient, or None if the URL has no account number, or no LLMClient matches.
        """
        netloc = self.parsed_url.netloc if self.parsed_url is not None else ""
        label = netloc.split(".")[0].lower() if netloc else ""
        account_number = account_number_from_url(url=self.url)
        if not label or not account_number:
            return None
        for llmclient in LLMClient.objects.filter(user_profile__account__account_number=account_number).select_related(
            "user_profile__user"
        ):
            if llmclient.rfc1034_compliant_name == label:
                return llmclient
        return None

    @property
    def llmclient_name(self) -> Optional[str]:
        """The LLMClient's name: an alias of :attr:`name`."""
        return self.name

    @property
    def name(self) -> Optional[str]:
        """
        The LLMClient's name.

        :returns: The name of the LLMClient, or else the name that was passed to the constructor or found in the URL, or
            None. A name from the URL is cut at its first hyphen.
        """
        if self._llmclient:
            self._name = self._llmclient.name

        return self._name

    @property
    def rfc1034_compliant_name(self) -> Optional[str]:
        """
        The LLMClient's name as a DNS label, e.g. ``example-llmclient-1`` for ``Example_LLMClient_1``.

        See :attr:`LLMClient.rfc1034_compliant_name`.

        :returns: The label, or None if there is no LLMClient.
        """
        if self._llmclient:
            return self._llmclient.rfc1034_compliant_name
        return None

    @cached_property
    def is_helper_ready(self) -> bool:
        """
        Whether the helper has found an LLMClient.

        If it hasn't, and the request is for an LLMClient, a missing user, account or name is logged as a warning.

        :returns: True if there is an LLMClient.
        """
        if self._is_llmclienthelper_ready:
            return self._is_llmclienthelper_ready

        if self.llmclient and isinstance(self._llmclient, LLMClient):
            self._is_llmclienthelper_ready = True
            return self._is_llmclienthelper_ready

        if not self.is_llmclient:
            return False
        if not self.user or not self.user.is_authenticated:
            llmclient_helper_logger.warning(
                "returning false because called with unauthenticated request",
            )
            return False
        if not self.account:
            llmclient_helper_logger.warning("returning false because called with no account")
            return False
        if not isinstance(self.name, str):
            llmclient_helper_logger.warning(
                "returning false because did not find a name for the llmclient.",
            )
            return False
        if not isinstance(self._llmclient, LLMClient):
            return False
        self._is_llmclienthelper_ready = True
        return self._is_llmclienthelper_ready

    @property
    def llmclienthelper_ready_state(self) -> str:
        """
        The state of the helper for log messages.

        :returns: ``Ready`` in green if :attr:`is_helper_ready` is True, or ``Not Ready`` in red.
        """
        return (
            logging.SmarterFormattedText.text("Ready", logging.SmarterFormattedText.BRIGHT_GREEN)
            if self.is_helper_ready
            else logging.SmarterFormattedText.text("Not Ready", logging.SmarterFormattedText.DARK_RED)
        )

    @property
    def ready(self) -> bool:
        """
        Whether the helper has an LLMClient and a user profile.

        It doesn't take :attr:`LLMClient.ready`, the state of the LLMClient's deployment, into account.

        :returns: True if :attr:`is_helper_ready` is True, and either the base class is ready or there is a user
            profile.
        """
        # there is a scenario where the SmarterRequestMixin is not ready but the LLMClientHelper is.
        if super().ready:
            return self.is_helper_ready
        return bool(self.is_helper_ready and self.user_profile)

    def to_json(self) -> SmarterDictType:
        """
        Return the helper's properties as a dictionary, for diagnostics.

        The configuration API returns it as its metadata if the request asks for verbose output.

        :returns: The properties by name, along with those that
            :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin` returns, whose values take precedence
            for the names that both have.
        """
        # pylint: disable=C0415
        from smarter.apps.core.customdomain.serializers import CustomDomainSerializer
        from smarter.apps.frontoffice.llmclient.serializers import LLMClientSerializer

        return self.sorted_dict(
            {
                "ready": self.ready,
                "name": self.name,
                "api_host": self.api_host,
                "llmclient_id": self.llmclient_id,
                "llmclient_name": self.llmclient_name,
                "llmclient_custom_domain": (
                    CustomDomainSerializer(self.llmclient_custom_domain) if self.llmclient_custom_domain else None
                ),
                "environment_api_domain": smarter_settings.environment_api_domain,
                "is_custom_domain": self.is_custom_domain,
                "is_deployed": self.is_deployed,
                "is_authentication_required": self.is_authentication_required,
                "is_helper_ready": self.is_helper_ready,
                "rfc1034_compliant_name": self.rfc1034_compliant_name,
                "llmclient": LLMClientSerializer(self.llmclient).data if self.llmclient else None,
                "url": self.url,
                **super().to_json(),
            }
        )

    @cached_property
    def api_host(self) -> Optional[str]:
        """
        The host of the API that the request was sent to.

        Examples:

        - ``https://hr.3141-5926-5359.alpha.api.example.com/config/``: ``hr.3141-5926-5359.alpha.api.example.com``
        - ``http://localhost:9357/api/v1/llm-clients/1/prompt/``: ``localhost:9357``
        - ``https://hr.example.com/config/``, in the LLMClient's custom domain: ``hr.example.com``
        - ``http://localhost:9357/workbench/llm-clients/<hashed_id>/prompt/``: the platform's API domain,
          ``api.localhost:9357``

        :returns: The URL's host if the URL is that of an API, or the LLMClient has a custom domain. Otherwise, the
            platform's API domain. None if there is no request, or it can't be for an LLMClient.
        """
        if not self.smarter_request:
            return None
        if not self.qualified_request:
            return None
        if self.is_smarter_api and isinstance(self._url, ParseResult):
            return self._url.netloc
        if self.is_custom_domain and isinstance(self._url, ParseResult):
            # example: hr.bots.example.com
            return self._url.netloc
        return smarter_settings.environment_api_domain

    @property
    def is_deployed(self) -> bool:
        """Whether there is an LLMClient, and it is deployed."""
        return self.llmclient.deployed if self.llmclient else False  # type: ignore[return-value]

    @cached_property
    def is_authentication_required(self) -> bool:
        """
        Whether the caller must be authenticated.

        :returns: True for a sandbox URL, and for an LLMClient to which an active API key is attached.
        """
        if self.is_llmclient_sandbox_url:
            return True

        if not self.llmclient:
            return False
        llmclientapikeys = LLMClientAPIKey.get_cached_objects(llmclient=self.llmclient)
        if llmclientapikeys.filter(api_key__is_active=True).exists():
            return True
        return False

    @property
    def llmclient(self) -> Optional[LLMClient]:
        """
        The LLMClient.

        If it isn't known yet, it is looked up by id, or else by :attr:`name` among the LLMClients of the user profile.

        :returns: The LLMClient, or None if there is no id, and none has the name, which is logged as an error.
        :raises LLMClient.DoesNotExist: If there is no LLMClient with the id.
        """
        if self._llmclient:
            return self._llmclient

        # cheapest possibility
        if self._llmclient_id:
            self._llmclient = LLMClient.get_cached_object(pk=self._llmclient_id)
            self._is_llmclienthelper_ready = True
            return self._llmclient

        # our expected case
        if self.user_profile and self.name:
            try:
                self._llmclient = LLMClient.get_cached_object(name=self.name, user_profile=self.user_profile)
                self._is_llmclienthelper_ready = True
                return self._llmclient
            except LLMClient.DoesNotExist:
                llmclient_helper_logger.error(
                    "did not find llmclient for %s name: %s",
                    self._user_profile,
                    self.name,
                )

        return self._llmclient

    @llmclient.setter
    def llmclient(self, llmclient: Optional[LLMClient]):
        """
        Set the LLMClient, along with the id and the name.

        :param llmclient: The LLMClient. None clears only the id and the name.
        :raises SmarterValueError: If the value is of another type.
        """
        if isinstance(llmclient, LLMClient):
            self._llmclient = llmclient
            self._llmclient_id = self._llmclient.id  # type: ignore[assignment]
            self._name = self._llmclient.name
            self._is_llmclienthelper_ready = True
        elif llmclient is None:
            self._llmclient_id = None
            self._name = None
        else:
            raise SmarterValueError(
                f"{self.formatted_class_name}.llmclient().setter expected a LLMClient instance or None, got {type(llmclient)}"
            )
        if hasattr(self, "is_helper_ready"):
            del self.is_helper_ready

    @cached_property
    def provider(self) -> Optional[Provider]:
        """
        The LLMClient's Provider.

        :returns: The Provider, or None if there is no LLMClient, or no Provider of that name.
        """
        if not self.llmclient:
            return None
        try:
            # FIX NOTE: self.llmclient.provider should be a foreign key to Provider.
            return Provider.get_cached_object(name=self.llmclient.provider, account=self.account)  # type: ignore[return-value]
        except Provider.DoesNotExist:
            return None

    @property
    def llmclient_plugins_list(self) -> list[LLMClientPlugin]:
        """
        The LLMClient's links to its plugins.

        :returns: The links. The list is empty if there is no LLMClient.
        """
        if not self.llmclient:
            return []
        return list(LLMClientPlugin.get_cached_objects(llmclient=self.llmclient))

    @cached_property
    def llmclient_plugins_list_str(self) -> str:
        """
        The names and owners of the LLMClient's plugins, separated by commas.

        :returns: The text, e.g. ``weather (pk=42 ****Corp-j****@example.com)``.
        """
        plugins = self.llmclient_plugins_list
        return ", ".join(
            str(plugin.plugin_meta.name) + " (" + str(plugin.plugin_meta.user_profile) + ")" for plugin in plugins
        )

    @property
    def is_custom_domain(self) -> bool:
        """Whether the LLMClient has a custom domain, regardless of the host of the request."""
        return self.llmclient_custom_domain is not None

    @property
    def llmclient_custom_domain(self) -> Optional[CustomDomain]:
        """
        The LLMClient's custom domain.

        :returns: The custom domain that was passed to the constructor, or else that of the LLMClient, or None.
        """
        if self._llmclient_custom_domain:
            return self._llmclient_custom_domain
        llmclient = self.llmclient
        if not llmclient:
            return None
        custom_domain = llmclient.custom_domain
        if not custom_domain:
            return None

        try:
            self._llmclient_custom_domain = CustomDomain.objects.get(id=custom_domain.id)
        except CustomDomain.DoesNotExist:
            pass

        return self._llmclient_custom_domain


__all__ = [
    "LLMClientHelper",
]
