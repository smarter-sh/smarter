"""
Serializers of HTTP requests, primarily for the journal.

Serialized requests are stored in the journal and must not contain credentials. Therefore:

- Only the headers in :data:`SAFE_META_KEYS` are included. Cookies are never included.
- Credentials in the body are replaced (:func:`redact_body`).
- Sensitive query parameters, such as the session key of a chat, are masked.
"""

import re
from typing import Optional

import yaml
from django.contrib.auth.models import User
from django.http import HttpRequest
from django.http.request import RawPostDataException
from pydantic import JsonValue, TypeAdapter, ValidationError
from rest_framework import serializers

from smarter.common.const import SmarterHttpMethods
from smarter.common.utils.utils import (
    SENSITIVE_QUERY_PARAMETERS,
    mask_identifier,
    mask_url_query,
)

MAX_SERIALIZED_BODY_SIZE = 1024 * 1024
"""
The maximum size of a request body that is serialized, in bytes.

Only the size of a larger body is recorded.
"""

REDACTED_VALUE = "********"
"""The replacement for credentials in a serialized request body."""

SENSITIVE_BODY_KEYS = frozenset(
    {
        "access_key",
        "api_key",
        "apikey",
        "authorization",
        "client_secret",
        "credentials",
        "csrfmiddlewaretoken",
        "passwd",
        "password",
        "private_key",
        "secret",
        "secret_key",
        "session_key",
        "sessionid",
        "token",
    }
)
"""
The keys, in snake_case, whose values are credentials.

A key is also sensitive if it ends with an underscore followed by one of these names, e.g. ``proxyPassword`` or
``aws_secret_access_key``. Other partial matches aren't considered, so that values such as ``max_tokens`` are retained.
"""

_CAMEL_CASE_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
"""Matches the positions between two words of a camelCase name, at which it is split."""

JSON_VALUE: TypeAdapter[JsonValue] = TypeAdapter(JsonValue)
"""Validates that a parsed request body consists only of JSON types."""


def is_sensitive_body_key(key: str) -> bool:
    """
    Return whether the value of a key is a credential, according to :data:`SENSITIVE_BODY_KEYS`.

    :param key: The key, in snake_case, camelCase or kebab-case.
    :returns: True if the key is sensitive.
    """
    normalized = _CAMEL_CASE_BOUNDARY.sub("_", key).lower().replace("-", "_")
    if normalized in SENSITIVE_BODY_KEYS:
        return True
    return any(normalized.endswith("_" + sensitive) for sensitive in SENSITIVE_BODY_KEYS)


def redact_body(value: JsonValue) -> JsonValue:
    """
    Return a copy of a parsed request body in which credentials are replaced with :data:`REDACTED_VALUE`.

    The values of sensitive keys are replaced (:func:`is_sensitive_body_key`), and the ``spec.config.value`` field of
    Secret manifests.

    :param value: The parsed body, or a part of it.
    :returns: The redacted copy.
    """
    if isinstance(value, list):
        return [redact_body(item) for item in value]
    if not isinstance(value, dict):
        return value
    redacted: dict[str, JsonValue] = {}
    for key, item in value.items():
        if item is not None and is_sensitive_body_key(key):
            redacted[key] = REDACTED_VALUE
        else:
            redacted[key] = redact_body(item)
    if redacted.get("kind") == "Secret":
        spec = redacted.get("spec")
        config = spec.get("config") if isinstance(spec, dict) else None
        if isinstance(config, dict) and "value" in config:
            config["value"] = REDACTED_VALUE
    return redacted


def read_body(request: HttpRequest) -> bytes:
    """
    Return the raw body of a request.

    :param request: The HTTP request.
    :returns: The body. It is empty if the request has no body, or if it has already been read as a stream, e.g. for a
        file upload.
    """
    try:
        body = getattr(request, "body", None)
    except RawPostDataException:
        return b""
    if isinstance(body, (bytes, bytearray)):
        return bytes(body)
    return b""


def parse_body_text(text: str) -> JsonValue:
    """
    Parse the text of a request body as JSON or YAML.

    :param text: The text.
    :returns: The parsed value. If the text can't be parsed, or contains YAML types that JSON doesn't support, such as
        dates or integer keys, the text itself is returned.
    """
    try:
        return JSON_VALUE.validate_json(text)
    except ValidationError:
        pass
    try:
        return JSON_VALUE.validate_python(yaml.safe_load(text))
    except (yaml.YAMLError, ValidationError):
        return text


def serialize_body(request: HttpRequest) -> JsonValue:
    """
    Return the body of a request, parsed and redacted.

    :param request: The HTTP request.
    :returns: The result of :func:`serialize_body_bytes`.
    """
    body = read_body(request)
    retval = serialize_body_bytes(body)
    return retval


def serialize_body_bytes(body: bytes) -> JsonValue:
    """
    Return a body, parsed and redacted.

    This function is also used for the requests that a Proxy forwards and the responses of the LLM provider.

    :param body: The raw body.
    :returns: The parsed and redacted value for JSON and YAML, the original text for other text, or None if the body is
        empty. Only the size is returned, as ``{"size": n}``, if the body is binary, larger than
        :data:`MAX_SERIALIZED_BODY_SIZE`, or text that contains the name of a sensitive key and therefore can't be
        redacted reliably.
    """
    if not body:
        return None
    if len(body) > MAX_SERIALIZED_BODY_SIZE:
        return {"size": len(body)}
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        return {"size": len(body)}
    parsed = parse_body_text(text)
    if isinstance(parsed, (dict, list)):
        return redact_body(parsed)
    if any(is_sensitive_body_key(word) for word in re.findall(r"[A-Za-z0-9_-]+", text)):
        return {"size": len(body)}
    return text


SAFE_META_KEYS = frozenset(
    {
        "CONTENT_LENGTH",
        "CONTENT_TYPE",
        "HTTP_ACCEPT",
        "HTTP_ACCEPT_LANGUAGE",
        "HTTP_HOST",
        "HTTP_ORIGIN",
        "HTTP_REFERER",
        "HTTP_USER_AGENT",
        "HTTP_X_FORWARDED_FOR",
        "PATH_INFO",
        "QUERY_STRING",
        "REMOTE_ADDR",
        "REQUEST_METHOD",
        "SERVER_NAME",
        "SERVER_PORT",
    }
)
"""
The keys of ``request.META`` that are included in a serialized request.

Headers that contain credentials, such as ``HTTP_AUTHORIZATION``, ``HTTP_COOKIE`` and ``HTTP_X_CSRFTOKEN``, and the
environment variables of the server must not be added.
"""


def masked_query_string(query_string: str) -> str:
    """
    Mask the values of the sensitive parameters in a query string.

    :param query_string: The query string, without the leading ``?``, e.g. ``session_key=<key>&page=2``.
    :returns: The query string, in which the values of :data:`~smarter.common.utils.utils.SENSITIVE_QUERY_PARAMETERS`
        are masked with :func:`~smarter.common.utils.utils.mask_identifier`.
    """
    # mask_url_query() reads a url: "?" + the query string is a url with only a query.
    masked_url = mask_url_query("?" + query_string)
    # [1:] is the masked url without its leading "?".
    masked = masked_url[1:]
    return masked


def masked_parameters(parameters: dict[str, str]) -> dict[str, str]:
    """
    Mask the values of the sensitive parameters in a dictionary.

    :param parameters: The parameters, e.g. ``{"session_key": "<key>", "page": "2"}``.
    :returns: A copy, in which the values of :data:`~smarter.common.utils.utils.SENSITIVE_QUERY_PARAMETERS` are masked
        with :func:`~smarter.common.utils.utils.mask_identifier`.
    """
    masked: dict[str, str] = {}
    for name, value in parameters.items():
        if name in SENSITIVE_QUERY_PARAMETERS:
            value = mask_identifier(value)
        masked[name] = value
    return masked


class UserSerializer(serializers.ModelSerializer):
    """
    Serializes a ``User`` as its username.

    .. warning::

        Do not add sensitive fields, such as the email address. The result is stored in the journal.

    **Example**

    .. code-block:: python

        from smarter.lib.django.http.serializers import UserSerializer
        from django.contrib.auth.models import User

        user = User(username="alice")
        serializer = UserSerializer(user)
        print(serializer.data)
        # Output: {'username': 'alice'}
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        model = User
        fields = [
            "username",
        ]


class HttpAnonymousRequestSerializer(serializers.Serializer):
    """
    Serializes a request without its user.

    Credentials are removed or masked, as described in :mod:`smarter.lib.django.http.serializers`. For authenticated
    requests, use :class:`HttpAuthenticatedRequestSerializer`.

    :param str url: The absolute URL, or None if it can't be determined.
    :param str method: The HTTP method, e.g. ``GET``.
    :param dict GET: The query parameters.
    :param dict POST: The form data.
    :param dict META: The headers in :data:`SAFE_META_KEYS`.
    :param body: The parsed and redacted body (:func:`serialize_body`).
    :param str path: The path of the URL.
    :param str encoding: The encoding of the form data.
    :param str content_type: The MIME type of the body.

    **Example**

    .. code-block:: python

        from smarter.lib.django.http.serializers import HttpAnonymousRequestSerializer
        from django.http import HttpRequest

        request = HttpRequest()
        request.method = "GET"
        request.path = "/api/v1/resource/"
        request.GET = {"search": "test"}
        request.encoding = "utf-8"
        request.content_type = "application/json"

        serializer = HttpAnonymousRequestSerializer(request)
        print(serializer.data)
        # {
        #     'url': None,
        #     'method': 'GET',
        #     'GET': {'search': 'test'},
        #     'POST': {},
        #     'META': {},
        #     'body': None,
        #     'path': '/api/v1/resource/',
        #     'encoding': 'utf-8',
        #     'content_type': 'application/json'
        # }
    """

    url = serializers.SerializerMethodField()
    method = serializers.ChoiceField(
        choices=[SmarterHttpMethods.GET, SmarterHttpMethods.POST, SmarterHttpMethods.PUT, SmarterHttpMethods.DELETE]
    )
    GET = serializers.DictField(child=serializers.CharField())
    POST = serializers.DictField(child=serializers.CharField())
    META = serializers.SerializerMethodField()
    body = serializers.SerializerMethodField()
    path = serializers.CharField()
    encoding = serializers.CharField()
    content_type = serializers.CharField()

    # pylint: disable=missing-class-docstring
    class Meta:
        fields = "__all__"
        extra_kwargs = {
            "url": {"required": False},
            "method": {"required": False},
            SmarterHttpMethods.GET: {"required": False},
            SmarterHttpMethods.POST: {"required": False},
            "path": {"required": False},
            "encoding": {"required": False},
            "content_type": {"required": False},
        }
        model = HttpRequest

    def to_representation(self, instance):
        """
        Serialize a request, and mask its URL and parameters.

        :param instance: The request.
        :returns: The serialized request.
        """
        ret = super().to_representation(instance)
        ret["url"] = mask_url_query(self.get_url(instance)) or None
        for name in (SmarterHttpMethods.GET, SmarterHttpMethods.POST):
            parameters = ret.get(name)
            if isinstance(parameters, dict):
                ret[name] = masked_parameters(parameters)
        return ret

    def get_url(self, obj) -> Optional[str]:
        """
        Return the absolute URL of the request in the ``request`` attribute of an object.

        :param obj: The object.
        :returns: The URL, or None if there is no request or its URL can't be determined.
        """
        if not obj:
            return None
        request = getattr(obj, "request", None)
        if not request:
            return None
        if not hasattr(request, "build_absolute_uri"):
            return None
        url = request.build_absolute_uri()
        return url

    def get_META(self, obj) -> dict[str, str]:  # pylint: disable=invalid-name
        """
        Return the values in ``request.META`` whose keys are in :data:`SAFE_META_KEYS`.

        :param obj: The request.
        :returns: The values as strings, with sensitive query parameters masked.
        """
        meta = getattr(obj, "META", None)
        if not isinstance(meta, dict):
            return {}
        safe_meta = {}
        for key in SAFE_META_KEYS:
            if key in meta:
                safe_meta[key] = str(meta[key])
        if "QUERY_STRING" in safe_meta:
            safe_meta["QUERY_STRING"] = masked_query_string(safe_meta["QUERY_STRING"])
        if "HTTP_REFERER" in safe_meta:
            safe_meta["HTTP_REFERER"] = mask_url_query(safe_meta["HTTP_REFERER"])
        return safe_meta

    def get_body(self, obj: HttpRequest) -> JsonValue:
        """
        Return the parsed and redacted body of a request.

        :param obj: The request.
        :returns: The result of :func:`serialize_body`.
        """
        return serialize_body(obj)

    def create(self, validated_data) -> HttpRequest:
        """
        Create a request from validated data.

        :param validated_data: The attributes of the request.
        :returns: The request.
        """
        req = HttpRequest()
        for attr, value in validated_data.items():
            setattr(req, attr, value)
        return req

    def update(self, instance: HttpRequest, validated_data):
        """
        Update the attributes of a request from validated data.

        :param instance: The request.
        :param validated_data: The new values of the attributes.
        :returns: The same request.
        """
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        return instance


class HttpAuthenticatedRequestSerializer(HttpAnonymousRequestSerializer):
    """
    Serializes a request, including the username of its user.

    :param user: The username. All other fields are inherited from :class:`HttpAnonymousRequestSerializer`.

    **Example**

    .. code-block:: python

        from smarter.lib.django.http.serializers import HttpAuthenticatedRequestSerializer
        from django.http import HttpRequest
        from django.contrib.auth.models import User

        request = HttpRequest()
        request.method = "POST"
        request.path = "/api/v1/secure/"
        request.POST = {"data": "value"}
        request.encoding = "utf-8"
        request.content_type = "application/json"
        request.user = User(username="bob")

        serializer = HttpAuthenticatedRequestSerializer(request)
        print(serializer.data["user"])
        # bob
    """

    user = UserSerializer()

    # pylint: disable=missing-class-docstring
    class Meta:
        fields = "__all__"
        read_only_fields = fields
        extra_kwargs = {
            "user": {"required": False},
        }
        model = HttpRequest

    def to_representation(self, instance):
        """
        Serialize a request, with the username as the value of ``user``.

        :param instance: The request.
        :returns: The serialized request.
        """
        ret = super().to_representation(instance)
        ret["user"] = ret["user"]["username"]
        return ret
