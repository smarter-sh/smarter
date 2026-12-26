"""
The fifth layer of the request mixin: the request's body, parsed as JSON or YAML.

A Smarter request can carry a chat message in JSON, or a manifest, which is usually YAML. The CLI sends YAML manifests
with a JSON content type, which Django REST Framework (DRF) rejects.
:attr:`SmarterRequestBodyMixin.data` returns the parsed body in either case.

**How it works**

1. The raw body is read first, so that Django keeps a copy. DRF consumes the request's stream when it parses the body.
2. The body that DRF parsed is used, if there is one.
3. Otherwise, the raw body is parsed as JSON, and if that fails, as YAML.

**Privacy**

A body can contain a Secret or a password. A body that can't be parsed is therefore logged only by its size and by the
position of the error, never by its text.
"""

from functools import cached_property
from typing import Any, Optional, Union

import yaml
from django.http.request import RawPostDataException
from rest_framework.exceptions import ParseError
from rest_framework.request import Request as RestFrameworkRequest

from smarter.lib import json, logging
from smarter.lib.typing import SmarterDictType

from .routes import SmarterRequestRoutesMixin
from .utils import should_log

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class SmarterRequestBodyMixin(SmarterRequestRoutesMixin):
    """
    The body of a request, as Python data.

    It is the fifth layer of :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin`, and isn't
    instantiated on its own. Its one public property is :attr:`data`, from which the brokers read the manifest, and the
    next layer the session key.

    DRF's parser is tried first. When it rejects the body, e.g. a YAML manifest that the CLI sends with a JSON content
    type, the raw body is parsed instead. A body that neither can parse is an empty dict, not an error.
    """

    @cached_property
    def data(self) -> Optional[Union[SmarterDictType, list[Any], str]]:
        """
        Return the request's body, parsed as JSON or YAML.

        The body is parsed once, when the property is first read.

        :returns: The parsed body, usually a dict, an empty dict if the body is empty or
            can't be parsed, or None if there is no request or the request is not qualified
            (:attr:`~smarter.apps.core.account.mixins.request.url.SmarterRequestUrlMixin.qualified_request`).
        """
        if self._data:
            return self._data

        if not self.smarter_request:
            return None
        if not self.qualified_request:
            return None
        self._cache_raw_body_before_drf_parses_it()
        body_str = self._request_data_from_drf()
        if not body_str and "multipart" not in (getattr(self.smarter_request, "content_type", None) or ""):
            # after a ParseError, DRF caches empty data, so later calls get {} instead of an error.
            body_str = self._request_body_as_str(body_str)

        if body_str is not None:
            self._parse_request_body(body_str)

        self._data = self._data or {}
        return self._data

    def _cache_raw_body_before_drf_parses_it(self) -> None:
        """
        Read the raw body of a DRF request that is not multipart, so that Django caches it, for :attr:`data`.

        DRF's ``.data`` consumes the request's stream. Reading the raw body first allows
        :meth:`_request_body_as_str` to return it if DRF's parser rejects it.
        """
        if isinstance(self.smarter_request, RestFrameworkRequest) and "multipart" not in (
            self.smarter_request.content_type or ""
        ):
            # DRF's .data consumes the request stream. Read the raw body first, which Django
            # caches, so that plan-B below can still parse it if DRF's parser rejects it.
            # For example, the cli sends yaml manifests with a json content type.
            try:
                self.smarter_request.body  # pylint: disable=pointless-statement
            except RawPostDataException:
                pass

    def _request_data_from_drf(self) -> Union[SmarterDictType, bytes, str, bytearray, None]:
        """
        Return the body as DRF parsed it, the first choice of :attr:`data`.

        :returns: The request's ``.data``, or None if the request has none or DRF can't parse it.
        """
        body_str: Union[SmarterDictType, bytes, str, bytearray, None] = None
        try:
            # plan-A is to use .data attribute if available (DRF Request)
            # and created with our custom smarter.apps.core.platform.api.parsers.YAMLParser()
            # which populates .data with parsed YAML or JSON.
            body_str = self.smarter_request.data  # type: ignore
        except (AttributeError, ParseError):
            body_str = None
        return body_str

    def _request_body_as_str(
        self, body_str: Union[SmarterDictType, bytes, str, bytearray, None]
    ) -> Union[SmarterDictType, bytes, str, bytearray, None]:
        """
        Read the raw request body and decode it as UTF-8, the second choice of :attr:`data`.

        :param body_str: The result of :meth:`_request_data_from_drf`, which is returned unchanged when the raw body is
            neither bytes nor bytearray.
        :returns: The decoded and stripped body, the body itself if it is a str that could not be
            decoded, None if decoding failed otherwise, or ``body_str``.
        """
        body: Union[SmarterDictType, bytes, str, bytearray, None] = None
        request = self.smarter_request
        if request is None:
            # data returns before it calls this without a request.
            return body_str
        try:
            body = request.body
        except RawPostDataException as e:
            logger.error(
                "failed to read request body due to RawPostDataException: %s",
                e,
            )
        if not isinstance(body, (str, bytearray, bytes)):
            logger.warning(
                "request body is not a string or bytes. Cannot parse request body of type %s",
                type(body).__name__,
            )
        try:
            if isinstance(body, (bytearray, bytes)):
                body_str = body.decode("utf-8").strip()
        except (AttributeError, UnicodeDecodeError):
            # a body may be a Secret manifest or a password, so only its size is logged.
            logger.warning(
                "request body of %d bytes could not be decoded as utf-8",
                len(body) if isinstance(body, (str, bytearray, bytes)) else 0,
            )
            body_str = body if isinstance(body, str) else None
        return body_str

    def _parse_request_body(self, body_str: Union[SmarterDictType, bytes, str, bytearray]) -> None:
        """
        Parse the request body as json, or as yaml if it isn't json, into ``self._data``, for :attr:`data`.

        :param body_str: The request body: already parsed (a dict or list), or text (str, bytes or bytearray).
        :returns: None
        """
        if isinstance(body_str, (dict, list)):
            self._data = body_str  # type: ignore
            return
        if not isinstance(body_str, (str, bytearray, bytes)):
            self._data = None
            return
        try:
            self._data = json.loads(body_str)
        except json.JSONDecodeError:
            self._parse_request_body_as_yaml(body_str)

    def _parse_request_body_as_yaml(self, body_str: Union[str, bytes, bytearray]) -> None:
        """
        Parse a request body that is not json as yaml, into ``self._data``, for :attr:`data`.

        Logs an error with the body's size and the place where parsing failed, never the body itself.

        :param body_str: The request body text.
        :returns: None
        """
        try:
            if isinstance(body_str, bytearray):
                # yaml reads str or bytes, not bytearray.
                body_str = bytes(body_str)
            self._data = yaml.safe_load(body_str) if isinstance(body_str, (str, bytes)) else None
        except yaml.YAMLError as e:
            # a body may be a Secret manifest or a password, so only its size and where it failed are
            # logged: str(e) quotes the line it failed on.
            mark = getattr(e, "problem_mark", None)
            logger.error(
                "failed to parse a request body of %d bytes: %s at line %s, column %s",
                len(body_str),
                getattr(e, "problem", None) or type(e).__name__,
                mark.line + 1 if mark else None,
                mark.column + 1 if mark else None,
            )
