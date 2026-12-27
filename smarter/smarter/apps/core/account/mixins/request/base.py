"""
The second layer of the request mixin: the request itself, its user, and authentication.

A view has no request when it is constructed, and an object can be given another request later. This layer holds the
request, and keeps everything that is derived from it consistent.

**How it works**

Assigning :attr:`SmarterRequestBase.smarter_request` does the following:

1. :meth:`~SmarterRequestBase.clear_cached_properties` discards every value that was parsed from the previous request.
2. The absolute URL of the request is built and parsed.
3. If Django has authenticated the request, its user becomes the mixin's user. Otherwise,
   :meth:`~SmarterRequestBase.authenticate` authenticates the API key in its ``Authorization`` header, because the
   mixin can be initialized before Django REST Framework authenticates the request.
"""

from datetime import datetime
from functools import cached_property
from typing import Optional
from urllib.parse import ParseResult, urlparse

from django.contrib.auth.models import AnonymousUser
from django.http import HttpRequest, QueryDict

from smarter.apps.core.account.mixins.account import UserType
from smarter.common.exceptions import SmarterValueError
from smarter.common.utils import smarter_build_absolute_uri
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

from .headers import SmarterRequestHeadersMixin
from .utils import SmarterRequestType, cached_property_names, should_log

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class SmarterRequestBase(SmarterRequestHeadersMixin):
    """
    The request that an object handles, what was parsed from it, and the request's user.

    It is the second layer of :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin`, and isn't
    instantiated on its own. Every later layer reads the request through :attr:`smarter_request`, whose setter clears
    every value that was parsed from the previous request. ``SmarterRequestMixin.__init__()`` sets the attributes that
    are declared here.

    The attributes that begin with an underscore hold the parsed values, and the properties of the later layers fill
    them in when they are first read. :attr:`is_authenticated` refers to the request's user here, whereas in
    :class:`~smarter.apps.core.account.mixins.account.AccountMixin` it also requires an account.
    """

    __slots__ = (
        "_instance_id",
        "_smarter_request",
        "_smarter_request_user",
        "_timestamp",
        "_url",
        "_url_account_number",
        "_parsed_url",
        "_params",
        "_session_key",
        "_data",
        "_cache_key",
        "_srm_ready",
    )

    _instance_id: int
    _smarter_request_user: Optional[UserType]
    _timestamp: datetime
    _url: Optional[ParseResult]
    _url_account_number: Optional[str]
    _parsed_url: Optional[ParseResult]
    _params: Optional[QueryDict]
    _session_key: Optional[str]
    _data: Optional[SmarterDictType]
    _cache_key: Optional[str]
    _srm_ready: bool

    def invalidate_cached_properties(self):
        """
        Clear every ``@cached_property`` of the instance, so that each is computed again when it is next read.

        The :attr:`smarter_request` setter calls it, through :meth:`clear_cached_properties`. It clears the cached
        properties of the subclasses too.
        """
        # a class is hashable; mypy checks the class against the instances' own __hash__ (python/mypy#11470).
        for name in cached_property_names(type(self)):  # type: ignore[arg-type]
            self.__dict__.pop(name, None)

    @property
    def smarter_request(self) -> SmarterRequestType:
        """
        Return the request.

        The property isn't named ``request``, because Django's views have an attribute of that name.

        :returns: The request, or None if there is none yet.
        """
        return self._smarter_request

    @smarter_request.setter
    def smarter_request(self, request: SmarterRequestType):
        """
        Set the request, clear the cached properties and parsed data, and resolve the request's user.

        :param request: The request, or None.
        :raises SmarterValueError: If the request's absolute url can't be built, or its user differs
            from the user already set.
        """
        self.clear_cached_properties()
        self._smarter_request = request
        self._data = None
        if request is not None:
            url = smarter_build_absolute_uri(request)
            if not url:
                raise SmarterValueError(
                    f"{self.srm_formatted_class_name}.smarter_request setter - could not build url from request: {request}"
                )
            self._url = urlparse(url)

            if self.is_authenticated:
                if not self.user:
                    self._smarter_request_user = request.user  # type: ignore
                    self.user = self._smarter_request_user
                else:
                    if (self.user != request.user) and not isinstance(self.user, AnonymousUser):
                        raise SmarterValueError(
                            f"{self.srm_formatted_class_name}.smarter_request setter - user mismatch: existing user: {self.user}, request user: {request.user}"
                        )
            else:
                # this duplicates the functionality of the DRF
                # authentication class. there are a variety of
                # cases where SmarterRequestMixin is initialized
                # before DRF reaches the point in its lifecycle
                # where authentication is performed. in those cases,
                # we attempt to authenticate here, to the same overall
                # effect.
                self.authenticate()

    @property
    def smarter_request_user(self) -> Optional[UserType]:
        """
        Return the user that the request came with.

        It is the user that was passed to the constructor, or else the request's own authenticated user. Read
        :attr:`user <smarter.apps.core.account.mixins.account.AccountMixin.user>` for the user that the object acts for,
        which an API key can also provide.

        :returns: The user, or None.
        """
        return self._smarter_request_user

    @property
    def timestamp(self) -> datetime:
        """
        Return the time at which this object was created.

        It stays the same for the life of the object, so that everything that is recorded for one request has the same
        time.

        :returns: The local time, without a time zone.
        """
        return self._timestamp

    @cached_property
    def srm_formatted_class_name(self) -> str:
        """
        Return the name of this mixin and the instance's id, formatted for logs and error messages.

        :returns: The formatted name.
        """
        class_name = f"{__package__}.SmarterRequestMixin[{id(self)}]"
        return self.formatted_text(class_name)

    def authenticate(self, api_token: Optional[bytes] = None, request: Optional[HttpRequest] = None) -> bool:
        """
        Authenticate the request using the API token in its ``Authorization`` header.

        The request is passed along, so that a token that was already authenticated for it, e.g.
        by the token middleware or by :class:`~smarter.apps.core.account.mixins.account.AccountMixin`'s own
        initialization, is not authenticated again.

        :param api_token: The API token to authenticate with. Defaults to the request's.
        :param request: The request that carries the token. Defaults to this mixin's request.
        :returns: True if there is an API token and the parent's ``authenticate()`` accepts it,
            otherwise False.
        """
        if api_token is None:
            api_token = self.api_token
        if request is None:
            request = self._smarter_request
        if not api_token:
            return False
        is_authenticated = super().authenticate(api_token=api_token, request=request)
        return is_authenticated

    def clear_cached_properties(self) -> None:
        """
        Clear the request, the values that were parsed from it, and all cached properties.

        The user and the account are kept.
        """
        self._smarter_request = None
        self._url = None
        self._url_account_number = None
        self._parsed_url = None
        self._params = None
        self._session_key = None
        self._data = None
        self._cache_key = None
        self.invalidate_cached_properties()

    @property
    def is_authenticated(self) -> bool:
        """
        Return True if the request's user is authenticated.

        :returns: The request user's ``is_authenticated``, or False if there is no request or
            user, or checking it raises.
        """
        try:
            return self.smarter_request.user.is_authenticated  # type: ignore
        except AttributeError:
            logger.debug(
                "request.user is not set or does not have is_authenticated attribute.",
            )
            return False
        # pylint: disable=broad-except
        except Exception as e:
            logger.warning(
                "unexpected error while checking authentication: %s",
                str(e),
            )

        return False
