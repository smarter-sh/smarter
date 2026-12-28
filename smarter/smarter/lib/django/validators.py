# pylint: disable=C0413,C0302
"""
Validation of the strings that users and clients provide, such as urls, email addresses and names.

The same formats occur in many parts of the platform. For example, the settings, the manifests and the api all contain
urls. :class:`SmarterValidator` contains one definition of each format, so that a value that is valid in one place is
valid everywhere, and every error has the same class and a clear message.

.. code-block:: python

    from smarter.lib.django.validators import SmarterValidator

    SmarterValidator.is_valid_port("8000")  # True
    SmarterValidator.is_valid_port("99999")  # False

Before you add a validator, check whether Python, Django or the ``validators`` package already provides it.
"""

import re
import warnings
from typing import Optional
from urllib.parse import urlparse, urlunparse

import validators
from django.apps import apps
from django.core.exceptions import AppRegistryNotReady, ValidationError

from smarter.common.conf.const import LOCAL_HOSTS
from smarter.common.const import SMARTER_API_SUBDOMAIN, SmarterEnvironments
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json, logging

# guard against Sphinx doc build circular import errors
validator_logging_is_active: bool = False
"""Whether the ``VALIDATOR_LOGGING`` waffle switch was active when the module was imported."""

if apps.ready:
    try:
        # this resolves an import issue in collect static assets where Django apps are not yet importable
        # pylint: disable=import-outside-toplevel,C0412
        from . import waffle

        validator_logging_is_active = waffle.switch_is_active(waffle.SmarterWaffleSwitches.VALIDATOR_LOGGING)
    # pylint: disable=broad-except
    except (AppRegistryNotReady, ImportError):
        pass


# pylint: disable=W0613
def should_log(level: int) -> bool:
    """
    Return whether the debug messages of the validators are logged.

    It is the condition of the module's logger.

    :param level: The log level of the message, which is ignored.
    :returns: Whether the ``VALIDATOR_LOGGING`` waffle switch was active when the module was imported.
    """
    return validator_logging_is_active


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


# pylint: disable=R0904
class SmarterValidator:
    """
    Static methods that verify the format of a string.

    Most formats have a pair of methods. Use ``validate_<format>()`` if an invalid value is an error, e.g. in the
    validator of a Pydantic model. It returns the value, or raises a
    :class:`~smarter.common.exceptions.SmarterValueError` that explains what is wrong. Use ``is_valid_<format>()`` in a
    condition. It returns True or False.

    .. code-block:: python

        SmarterValidator.is_valid_account_number("1234-5678-9012")  # True
        SmarterValidator.is_valid_account_number("123456789012")  # False
    """

    LOCAL_HOSTS = LOCAL_HOSTS
    """The hosts of local development environments, from :data:`smarter.common.conf.const.LOCAL_HOSTS`."""

    LOCAL_URLS = [f"http://{host}" for host in LOCAL_HOSTS] + [f"https://{host}" for host in LOCAL_HOSTS]
    """The http and https urls of the :attr:`LOCAL_HOSTS`."""

    VALID_ALPHNUMERIC_NO_SPACES_PATTERN = r"^[a-zA-Z0-9]+$"
    """One or more letters or digits."""

    VALID_ACCOUNT_NUMBER_PATTERN = r"^\d{4}-\d{4}-\d{4}$"
    """A Smarter account number, e.g. ``1234-5678-9012``."""

    VALID_LLM_CLIENT_SLUG_PATTERN = r"^[a-zA-Z0-9-]+$"
    """The slug of an LLMClient: letters, digits and hyphens."""

    VALID_PORT_PATTERN = r"^[0-9]{1,5}$"
    """A number with one to five digits."""

    VALID_URL_PATTERN = r"^(http|https)://[a-zA-Z0-9.-]+\.[a-zA-Z]{2,6}(:[0-9]{1,5})?$"
    """An http or https url without a path, whose top-level domain has two to six letters."""

    VALID_HOSTNAME_PATTERN = r"^(?!-)[A-Za-z0-9_-]{1,63}(?<!-)$"
    """One label of a hostname, which may contain underscores."""

    VALID_UUID_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
    """A UUID in lower case."""

    VALID_SESSION_KEY = r"^[a-fA-F0-9]{64}$"
    """A Smarter session key: 64 hexadecimal digits."""

    VALID_SEMANTIC_VERSION = r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(-(0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)(\.(0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*)?(\+[0-9a-zA-Z-]+(\.[0-9a-zA-Z-]+)*)?$"
    """A semantic version (https://semver.org), e.g. ``1.2.3`` or ``1.2.3-alpha.1``."""

    VALID_URL_FRIENDLY_STRING = r"^[a-zA-Z0-9._/-]+$"
    """Letters, digits, periods, underscores, slashes and hyphens."""

    VALID_CLEAN_STRING = r"^(?!-)[A-Za-z0-9_-]{1,63}(?<!-)(\.[A-Za-z0-9_-]{1,63})*$"
    """Labels of letters, digits, underscores and hyphens, separated by periods."""

    VALID_CLEAN_STRING_WITH_SPACES = r"^[\w\-\.~:\/\?#\[\]@!$&'()*+,;= %]+$"
    """Characters that are valid in a url, and spaces."""

    VALID_EMAIL_PATTERN = r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$"
    """An email address."""

    VALID_URL_ENDPOINT = r"^/[a-zA-Z0-9/_\-\{\}]+/$"  # NOTE: this allows placeholders like {id} in the url
    """A url path with a leading and a trailing slash, which may contain placeholders such as ``{id}``."""

    VALID_CAMEL_CASE = r"^[a-zA-Z0-9]+(?:[A-Z][a-z0-9]+)*$"
    """A camel case string.

    The pattern also matches an uppercase first letter.
    """

    VALID_SNAKE_CASE = r"^[a-z0-9]+(?:_[a-z0-9]+)*$"
    """A snake case string."""

    VALID_PASCAL_CASE = r"^[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)*$"
    """A Pascal case string."""

    SMARTER_ACCOUNT_NUMBER_REGEX = r"\b\d{4}-\d{4}-\d{4}\b"
    """A Smarter account number within a longer text."""

    @staticmethod
    def validate_camel_case(value: str) -> str:
        """
        Validate a camel case string.

        .. code-block:: python

            SmarterValidator.validate_camel_case("myCamelCase")  # "myCamelCase"
            SmarterValidator.validate_camel_case("NotCamelCase")  # raises SmarterValueError

        :param value: The string.
        :returns: The string.
        :raises SmarterValueError: If the string is empty, contains anything but letters, or begins with an uppercase
            letter.
        """
        logger.debug("%s", value)
        if not re.match(SmarterValidator.VALID_CAMEL_CASE, value):
            raise SmarterValueError(f"Invalid camel case {value}")
        if not value:
            raise SmarterValueError("Value cannot be empty")
        if not value[0].islower():
            raise SmarterValueError(f"Value must start with a lowercase letter: {value}")
        if not value[0].isalpha():
            raise SmarterValueError(f"Value must start with a letter: {value}")
        if not value[1:].isalnum():
            raise SmarterValueError(f"Value must be in camel case format: {value}")
        if not value[1:].isalpha():
            raise SmarterValueError(f"Value must be in camel case format: {value}")
        return value

    @staticmethod
    def is_valid_camel_case(value: str) -> bool:
        """
        Return whether a string is in camel case.

        See :meth:`validate_camel_case`.

        :param value: The string.
        :returns: True if it is valid.
        """
        logger.debug("%s", value)
        try:
            SmarterValidator.validate_camel_case(value)
            return True
        except SmarterValueError:
            logger.debug("invalid %s", value)
            return False

    @staticmethod
    def validate_snake_case(value: str) -> None:
        """
        Validate a snake case string.

        .. code-block:: python

            SmarterValidator.validate_snake_case("my_snake_case")  # None
            SmarterValidator.validate_snake_case("NotSnakeCase")  # raises SmarterValueError

        :param value: The string.
        :raises SmarterValueError: If the string is empty or not in snake case.
        """
        logger.debug("%s", value)
        if not value:
            raise SmarterValueError("Value cannot be empty")
        if not re.match(SmarterValidator.VALID_SNAKE_CASE, value):
            raise SmarterValueError(f"Invalid snake case {value}")
        return

    @staticmethod
    def is_valid_snake_case(value: str) -> bool:
        """
        Return whether a string is in snake case.

        Unlike the other methods, this one does not call its counterpart, because creating a ``SmarterValueError``
        writes to the log, and callers use this method to find names that need to be converted.

        :param value: The string.
        :returns: True if it is valid.
        """
        logger.debug("%s", value)
        valid = False
        if value:
            valid = re.match(SmarterValidator.VALID_SNAKE_CASE, value) is not None
        if not valid:
            logger.debug("invalid %s", value)
        return valid

    @staticmethod
    def validate_pascal_case(value: str) -> str:
        """
        Validate a Pascal case string that consists of a single word.

        .. code-block:: python

            SmarterValidator.validate_pascal_case("Pascal")  # "Pascal"
            SmarterValidator.validate_pascal_case("MyPascalCase")  # raises SmarterValueError

        :param value: The string.
        :returns: The string.
        :raises SmarterValueError: If the string is anything but an uppercase letter followed by lowercase letters.
        """
        logger.debug("%s", value)
        if not re.match(SmarterValidator.VALID_PASCAL_CASE, value):
            raise SmarterValueError(f"Invalid pascal case {value}")
        if not value:
            raise SmarterValueError("Value cannot be empty")
        if not value[0].isupper():
            raise SmarterValueError(f"Value must start with an uppercase letter: {value}")
        if not value[0].isalpha():
            raise SmarterValueError(f"Value must start with a letter: {value}")
        if not value[1:].islower():
            raise SmarterValueError(f"Value must be in pascal case format: {value}")
        if not value[1:].isalnum():
            raise SmarterValueError(f"Value must be in pascal case format: {value}")
        if not value[1:].isalpha():
            raise SmarterValueError(f"Value must be in pascal case format: {value}")
        return value

    @staticmethod
    def is_valid_pascal_case(value: str) -> bool:
        """
        Return whether a string is a single word in Pascal case.

        See :meth:`validate_pascal_case`.

        :param value: The string.
        :returns: True if it is valid.
        """
        logger.debug("%s", value)
        try:
            SmarterValidator.validate_pascal_case(value)
            return True
        except SmarterValueError:
            logger.debug("invalid %s", value)
            return False

    @staticmethod
    def validate_json(value: str) -> Optional[str]:
        """
        Validate JSON text.

        .. code-block:: python

            SmarterValidator.validate_json('{"key": "value"}')  # '{"key": "value"}'
            SmarterValidator.validate_json("not json")  # raises SmarterValueError

        :param value: The JSON text.
        :returns: The text, or None if it is empty or consists of whitespace.
        :raises SmarterValueError: If the value isn't a string, or isn't valid JSON.
        """
        logger.debug("checking a JSON value")
        try:
            if not isinstance(value, str):
                raise SmarterValueError("Value must be a string")
            if not value.strip():
                return None
            json.loads(value)
        except (ValueError, TypeError) as e:
            raise SmarterValueError("Invalid JSON value") from e
        return value

    @staticmethod
    def is_valid_json(value: str) -> bool:
        """
        Return whether a string is valid JSON.

        .. code-block:: python

            SmarterValidator.is_valid_json('{"a": 1}')  # True
            SmarterValidator.is_valid_json("{a: 1}")  # False

        :param value: The JSON text.
        :returns: True if it is valid or empty.
        """
        logger.debug("checking a JSON value")
        try:
            SmarterValidator.validate_json(value)
            return True
        except SmarterValueError:
            logger.debug("the JSON value is invalid")
            return False

    @staticmethod
    def validate_semantic_version(version: str) -> str:
        """
        Validate a semantic version.

        .. code-block:: python

            SmarterValidator.validate_semantic_version("1.2.3")  # "1.2.3"
            SmarterValidator.validate_semantic_version("1.2")  # raises SmarterValueError

        :param version: The version.
        :returns: The version.
        :raises SmarterValueError: If the string isn't a semantic version.
        """
        logger.debug("%s", version)
        if not re.match(SmarterValidator.VALID_SEMANTIC_VERSION, version):
            raise SmarterValueError(f"Invalid semantic version {version}")
        return version

    @staticmethod
    def is_valid_semantic_version(version: str) -> bool:
        """
        Return whether a string is a semantic version.

        :param version: The version.
        :returns: True if it is valid.
        """
        logger.debug("%s", version)
        try:
            SmarterValidator.validate_semantic_version(version)
            return True
        except SmarterValueError:
            logger.debug("invalid %s", version)
            return False

    @staticmethod
    def validate_is_not_none(value: Optional[str]) -> str:
        """
        Validate that a value is neither None nor empty.

        :param value: The value.
        :returns: The value.
        :raises SmarterValueError: If the value is None or empty.
        """
        logger.debug("checking that a value is set")
        if value is None:
            raise SmarterValueError("Value cannot be None")
        if not value:
            raise SmarterValueError("Value cannot be empty")
        return value

    @staticmethod
    def is_not_none(value: Optional[str]) -> bool:
        """
        Return whether a value is neither None nor empty.

        :param value: The value.
        :returns: True if the value is set.
        """
        logger.debug("checking that a value is set")
        try:
            SmarterValidator.validate_is_not_none(value)
            return True
        except SmarterValueError:
            logger.debug("the value is not set")
            return False

    @staticmethod
    def validate_session_key(session_key: str) -> str:
        """
        Validate a Smarter session key.

        .. code-block:: python

            SmarterValidator.validate_session_key("invalid")  # raises SmarterValueError

        :param session_key: The session key.
        :returns: The session key.
        :raises SmarterValueError: If the string doesn't consist of 64 hexadecimal digits.
        """
        logger.debug("checking a session key")
        if not re.match(SmarterValidator.VALID_SESSION_KEY, session_key):
            raise SmarterValueError("Invalid session key")
        return session_key

    @staticmethod
    def validate_account_number(account_number: str) -> str:
        """
        Validate a Smarter account number.

        .. code-block:: python

            SmarterValidator.validate_account_number("1234-5678-9012")  # "1234-5678-9012"
            SmarterValidator.validate_account_number("invalid")  # raises SmarterValueError

        :param account_number: The account number.
        :returns: The account number.
        :raises SmarterValueError: If the string doesn't have the format ``1234-5678-9012``.
        """
        logger.debug("%s", account_number)
        if not re.match(SmarterValidator.VALID_ACCOUNT_NUMBER_PATTERN, account_number):
            raise SmarterValueError(f"Invalid account number {account_number}")
        return account_number

    @staticmethod
    def validate_llmclient_slug(slug: str) -> str:
        """
        Validate an LLMClient's slug.

        .. code-block:: python

            SmarterValidator.validate_llmclient_slug("example-slug")  # "example-slug"
            SmarterValidator.validate_llmclient_slug("invalid slug")  # raises SmarterValueError

        :param slug: The slug.
        :returns: The slug.
        :raises SmarterValueError: If the string is empty, or contains anything but letters, digits and hyphens.
        """
        logger.debug("%s", slug)
        if not re.match(SmarterValidator.VALID_LLM_CLIENT_SLUG_PATTERN, slug):
            raise SmarterValueError(f"Invalid llmclient slug {slug}")
        return slug

    @staticmethod
    def validate_username(username: str) -> str:
        """
        Validate a username.

        .. code-block:: python

            SmarterValidator.validate_username("valid_username")  # "valid_username"
            SmarterValidator.validate_username("invalid username")  # raises SmarterValueError

        :param username: The username.
        :returns: The username.
        :raises SmarterValueError: If the string is empty, or contains anything but letters, digits, underscores,
            periods and hyphens.
        """
        logger.debug("checking a username")
        if not re.match(r"^[a-zA-Z0-9_.-]+$", username):
            raise SmarterValueError("Invalid username")
        return username

    @staticmethod
    def validate_domain(domain: Optional[str]) -> Optional[str]:
        """
        Validate a domain.

        None, an empty string and the :attr:`LOCAL_HOSTS` are accepted. As in hostnames, underscores are allowed.

        .. code-block:: python

            SmarterValidator.validate_domain("example.com")  # "example.com"
            SmarterValidator.validate_domain("exa mple.com")  # raises SmarterValueError

        :param domain: The domain, which may include a port.
        :returns: The domain.
        :raises SmarterValueError: If the domain isn't a valid hostname.
        """
        logger.debug("%s", domain)
        if isinstance(domain, str) and domain not in SmarterValidator.LOCAL_HOSTS + [None, ""]:
            SmarterValidator.validate_hostname(domain.split(":")[0])
            SmarterValidator.validate_url("http://" + domain)
        return domain

    @staticmethod
    def validate_email(email: str) -> str:
        """
        Validate an email address.

        .. code-block:: python

            SmarterValidator.validate_email("user@example.com")  # "user@example.com"
            SmarterValidator.validate_email("invalid")  # raises SmarterValueError

        :param email: The email address.
        :returns: The email address.
        :raises SmarterValueError: If the string isn't an email address.
        """
        logger.debug("checking an email address")

        if not isinstance(email, str) or not re.match(SmarterValidator.VALID_EMAIL_PATTERN, email):
            raise SmarterValueError("Invalid email address")
        return email

    @staticmethod
    def validate_ip(ip: str) -> str:
        """
        Validate an IPv4 address.

        .. code-block:: python

            SmarterValidator.validate_ip("192.168.1.1")  # "192.168.1.1"
            SmarterValidator.validate_ip("::1")  # raises SmarterValueError

        :param ip: The IP address.
        :returns: The IP address.
        :raises SmarterValueError: If the string isn't an IPv4 address.
        """
        logger.debug("%s", ip)
        try:
            # pylint: disable=import-outside-toplevel
            from django.core.validators import validate_ipv4_address

            validate_ipv4_address(ip)
        except ValidationError as e:
            raise SmarterValueError(f"Invalid IP address {ip}") from e
        return ip

    @staticmethod
    def validate_port(port: str) -> str:
        """
        Validate a port number.

        .. code-block:: python

            SmarterValidator.validate_port("8080")  # "8080"
            SmarterValidator.validate_port("99999")  # raises SmarterValueError

        :param port: The port.
        :returns: The port.
        :raises SmarterValueError: If the string isn't a number from 0 to 65535.
        """
        logger.debug("%s", port)
        if not re.match(SmarterValidator.VALID_PORT_PATTERN, port):
            raise SmarterValueError(f"Invalid port {port}")
        if not port.isdigit():
            raise SmarterValueError(f"Port must be numeric: {port}")
        port_num = int(port)
        if not 0 <= port_num <= 65535:
            raise SmarterValueError(f"Port out of range (0-65535): {port}")
        return port

    @staticmethod
    def validate_url_path(path: str) -> str:
        """
        Validate a url path.

        .. code-block:: python

            SmarterValidator.validate_url_path("/api/v1/resource/")  # "/api/v1/resource/"
            SmarterValidator.validate_url_path("invalid_path")  # raises SmarterValueError

        :param path: The path.
        :returns: The path.
        :raises SmarterValueError: If the string doesn't begin with a slash, or contains characters that aren't valid in
            a path.
        """
        logger.debug("%s", path)
        if not path.startswith("/"):
            raise SmarterValueError(f"Invalid URL path {path}. Must start with '/'")
        if not bool(re.fullmatch(r"/[A-Za-z0-9._~!$&'()*+,;=:@/-]*", path)):
            raise SmarterValueError(f"Invalid URL path {path}")
        return path

    @staticmethod
    def is_local_url(url: str) -> bool:
        """
        Return whether the host of a url is one of the :attr:`LOCAL_HOSTS`.

        Only the scheme and host are compared, so a url with ``http://localhost`` in its path or query string isn't
        local.

        :param url: The url.
        :returns: True if the url is an http or https url with a local host.
        """
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return False
        local_url = f"{parsed.scheme}://{parsed.netloc}"
        is_local = local_url in SmarterValidator.LOCAL_URLS
        return is_local

    @staticmethod
    def validate_url(url: str) -> str:
        """
        Validate an http or https url.

        Local urls are accepted. A url that Django rejects is validated again with less strict rules, so that hosts
        without a top-level domain, e.g. Kubernetes services, are accepted.

        .. code-block:: python

            SmarterValidator.validate_url("https://example.com")  # "https://example.com"
            SmarterValidator.validate_url("invalid_url")  # raises SmarterValueError

        :param url: The url.
        :returns: The url.
        :raises SmarterValueError: If the url is empty, or isn't valid.
        """
        logger.debug("checking a url")
        valid_protocols = ["http", "https"]
        if not url:
            raise SmarterValueError(f"Invalid url {url}")
        if not isinstance(url, str):
            raise SmarterValueError(f"Invalid url {url}. Should be a string")
        if SmarterValidator.is_local_url(url):
            return url
        try:
            # pylint: disable=C0415
            from django.core.validators import URLValidator

            validator = URLValidator(schemes=valid_protocols)
            validator(url)
            parsed = urlparse(url)
            if parsed.hostname:
                SmarterValidator.validate_hostname(parsed.hostname)
        except ValidationError as e:
            return SmarterValidator._validate_url_rejected_by_django(url, valid_protocols, e)
        return url

    @staticmethod
    def _validate_url_rejected_by_django(url: str, valid_protocols: list[str], error: ValidationError) -> str:
        """
        Validate a url that Django's ``URLValidator`` rejected, with less strict rules.

        An http or https url is accepted if it has a host, or if the ``validators`` package accepts it.

        :param url: The url.
        :param valid_protocols: The accepted schemes.
        :param error: The ``ValidationError`` of Django's validator, which becomes the cause of the exception.
        :returns: The url.
        :raises SmarterValueError: If the url has another scheme, or none of the rules accepts it.
        """
        parsed = urlparse(url)
        if parsed.scheme not in valid_protocols:
            raise SmarterValueError(f"Invalid url protocol {parsed.scheme}") from error
        if parsed.scheme and parsed.netloc:
            return url
        if url.startswith("localhost"):
            return url
        if SmarterValidator.is_valid_ip(url):
            return url
        if validators.url(url):
            parsed = urlparse(url)
            if parsed.scheme in valid_protocols:
                return url
        raise SmarterValueError(f"Invalid url {url}") from error

    @staticmethod
    def validate_hostname(hostname: str) -> str:
        """
        Validate a hostname.

        The wildcards of Django's ``ALLOWED_HOSTS``, i.e. a leading period or ``*`` as the first label, are accepted.

        .. code-block:: python

            SmarterValidator.validate_hostname("example.com:80")  # "example.com"
            SmarterValidator.validate_hostname(".api.localhost")  # "api.localhost"
            SmarterValidator.validate_hostname("invalid_hostname!")  # raises SmarterValueError

        :param hostname: The hostname, which may include a port.
        :returns: The hostname, without a port and without leading and trailing periods.
        :raises SmarterValueError: If the hostname or port isn't valid.
        """
        logger.debug("%s", hostname)
        # Accept Django wildcard hostnames starting with a dot (e.g., .api.localhost)
        if hostname.startswith("."):
            # Allow leading dot for ALLOWED_HOSTS wildcard, validate the rest
            hostname = hostname[1:]
            if not hostname:
                raise SmarterValueError("Invalid hostname . (dot only)")
        if ":" in hostname:
            # rsplit: a value with more than one colon, e.g. "::1", is refused below, not by a ValueError.
            hostname, port = hostname.rsplit(":", 1)
            if not port.isdigit() or not 0 <= int(port) <= 65535:
                raise SmarterValueError(f"Invalid port {port}")
        if len(hostname) > 255:
            raise SmarterValueError(f"Invalid hostname {hostname}")
        if hostname and hostname[-1] == ".":
            hostname = hostname[:-1]  # strip exactly one dot from the right, if present
        labels = hostname.split(".")
        if labels[0] == "*":
            # Wildcard only allowed as the leftmost label
            labels = labels[1:]
            if not labels:
                raise SmarterValueError(f"Invalid hostname {hostname}")
        allowed = re.compile(SmarterValidator.VALID_HOSTNAME_PATTERN, re.IGNORECASE)
        if all(allowed.match(x) for x in labels):
            return hostname
        raise SmarterValueError(f"Invalid hostname {hostname}")

    @staticmethod
    def validate_uuid(uuid: str) -> str:
        """
        Validate a UUID in lower case.

        .. code-block:: python

            SmarterValidator.validate_uuid("invalid")  # raises SmarterValueError

        :param uuid: The UUID.
        :returns: The UUID.
        :raises SmarterValueError: If the string isn't a UUID in lower case.
        """
        logger.debug("%s", uuid)
        if not re.match(SmarterValidator.VALID_UUID_PATTERN, uuid):
            raise SmarterValueError(f"Invalid UUID {uuid}")
        return uuid

    @staticmethod
    def validate_clean_string(v: str) -> str:
        """
        Validate a string that consists of letters, digits, underscores, hyphens and periods.

        .. code-block:: python

            SmarterValidator.validate_clean_string("valid_string-123")  # "valid_string-123"
            SmarterValidator.validate_clean_string("invalid string!")  # raises SmarterValueError

        :param v: The string.
        :returns: The string.
        :raises SmarterValueError: If the string is empty, contains other characters, or begins with a hyphen or period.
        """
        logger.debug("%s", v)
        if not re.match(SmarterValidator.VALID_CLEAN_STRING, v):
            raise SmarterValueError(f"Invalid clean string {v}")
        return v

    @staticmethod
    def validate_http_request_header_key(key: str) -> str:
        """
        Validate the name of an HTTP request header.

        .. code-block:: python

            SmarterValidator.validate_http_request_header_key("X-Custom-Header")  # "X-Custom-Header"
            SmarterValidator.validate_http_request_header_key("Invalid Header!")  # raises SmarterValueError

        :param key: The name of the header.
        :returns: The name.
        :raises SmarterValueError: If the name is empty, or contains characters that RFC 9110 doesn't permit.
        """
        logger.debug("%s", key)
        if not key.isascii() or not re.match(r"^[!#$%&'*+\-.^_`|~0-9a-zA-Z]+$", key):
            raise SmarterValueError("Header name contains invalid characters or is not ASCII.")
        return key

    @staticmethod
    def validate_http_request_header_value(value: str) -> str:
        """
        Verify that a string can be the value of an HTTP header.

        Line breaks aren't permitted, because a client could use them to add headers of its own.

        :param value: The value.
        :returns: The value.
        :raises SmarterValueError: If the value contains control characters other than tabs, or characters outside of
            Latin-1.
        """
        logger.debug("checking a header value")
        if not re.match(r"^[\t\x20-\x7E\x80-\xFF]*$", value):
            raise SmarterValueError("Header value contains invalid characters (e.g., control characters).")
        return value

    # --------------------------------------------------------------------------
    # boolean helpers
    # --------------------------------------------------------------------------
    @staticmethod
    def is_valid_http_request_header_key(key: str) -> bool:
        """
        Return whether a string can be the name of an HTTP header.

        Letters, digits and certain punctuation characters are permitted, but no spaces or colons.

        .. code-block:: python

            SmarterValidator.is_valid_http_request_header_key("X-Api-Key")  # True
            SmarterValidator.is_valid_http_request_header_key("X Api Key")  # False

        :param key: The name of the header.
        :returns: True if it is valid.
        """
        logger.debug("%s", key)
        try:
            SmarterValidator.validate_http_request_header_key(key)
            return True
        except SmarterValueError:
            logger.debug("invalid %s", key)
            return False

    @staticmethod
    def is_valid_http_request_header_value(value: str) -> bool:
        """
        Return whether a string can be the value of an HTTP header.

        Line breaks aren't permitted, because a client could use them to add headers of its own.

        :param value: The value.
        :returns: True if it is valid. See :meth:`validate_http_request_header_value`.
        """
        logger.debug("checking a header value")
        try:
            SmarterValidator.validate_http_request_header_value(value)
            return True
        except SmarterValueError:
            logger.debug("the header value is invalid")
            return False

    @staticmethod
    def is_valid_session_key(session_key: str) -> bool:
        """
        Return whether a string has the format of a chat session key.

        The method doesn't determine whether the session exists.

        :param session_key: The session key.
        :returns: True if it is valid. See :meth:`validate_session_key`.
        """
        logger.debug("checking a session key")
        try:
            SmarterValidator.validate_session_key(session_key)
            return True
        except SmarterValueError:
            logger.debug("the session key is invalid")
            return False

    @staticmethod
    def is_valid_account_number(account_number: str) -> bool:
        """
        Return whether a string has the format of an account number, i.e. three groups of four digits.

        The method doesn't determine whether the Account exists.

        :param account_number: The account number, e.g. ``1234-5678-9012``.
        :returns: True if it is valid.
        """
        logger.debug("%s", account_number)
        try:
            SmarterValidator.validate_account_number(account_number)
            return True
        except SmarterValueError:
            logger.debug("invalid %s", account_number)
            return False

    @staticmethod
    def is_valid_llmclient_slug(slug: str) -> bool:
        """
        Return whether a string can be the slug of an LLMClient, which is part of its url.

        Letters, digits and hyphens are permitted.

        .. code-block:: python

            SmarterValidator.is_valid_llmclient_slug("my-chatbot")  # True
            SmarterValidator.is_valid_llmclient_slug("my_chatbot")  # False

        :param slug: The slug.
        :returns: True if it is valid.
        """
        logger.debug("%s", slug)
        try:
            SmarterValidator.validate_llmclient_slug(slug)
            return True
        except SmarterValueError:
            logger.debug("invalid %s", slug)
            return False

    @staticmethod
    def is_valid_username(username: str) -> bool:
        """
        Return whether a string can be the username of a new user.

        :param username: The username.
        :returns: True if it is valid. See :meth:`validate_username`.
        """
        logger.debug("checking a username")
        try:
            SmarterValidator.validate_username(username)
            return True
        except SmarterValueError:
            logger.debug("the username is invalid")
            return False

    @staticmethod
    def is_valid_domain(domain: str) -> bool:
        """
        Return whether a string is a valid domain.

        See :meth:`validate_domain`.

        :param domain: The domain.
        :returns: True if it is valid or empty.
        """
        logger.debug("%s", domain)
        try:
            SmarterValidator.validate_domain(domain)
            return True
        except SmarterValueError:
            logger.debug("invalid %s", domain)
            return False

    @staticmethod
    def is_valid_email(email: str) -> bool:
        """
        Return whether a string has the format of an email address.

        .. code-block:: python

            SmarterValidator.is_valid_email("ada@example.com")  # True
            SmarterValidator.is_valid_email("ada@example")  # False

        :param email: The email address.
        :returns: True if it is valid. The method doesn't determine whether the address exists.
        """
        logger.debug("checking an email address")
        try:
            SmarterValidator.validate_email(email)
            return True
        except (SmarterValueError, ValueError):
            logger.debug("the email address is invalid")
            return False

    @staticmethod
    def is_valid_ip(ip: str) -> bool:
        """
        Return whether a string is an IPv4 address.

        .. code-block:: python

            SmarterValidator.is_valid_ip("192.168.0.1")  # True
            SmarterValidator.is_valid_ip("::1")  # False

        :param ip: The IP address.
        :returns: True if it is valid. IPv6 addresses aren't supported.
        """
        logger.debug("%s", ip)
        try:
            SmarterValidator.validate_ip(ip)
            return True
        except SmarterValueError:
            logger.debug("invalid %s", ip)
            return False

    @staticmethod
    def is_valid_port(port: str) -> bool:
        """
        Return whether a string is the number of a TCP port.

        :param port: The port, as text.
        :returns: True if it is valid. See :meth:`validate_port`.
        """
        logger.debug("%s", port)
        try:
            SmarterValidator.validate_port(port)
            return True
        except SmarterValueError:
            logger.debug("invalid %s", port)
            return False

    @staticmethod
    def is_valid_url(url: str) -> bool:
        """
        Return whether a string is a valid http or https url.

        See :meth:`validate_url`.

        :param url: The url.
        :returns: True if it is valid.
        """
        logger.debug("checking a url")
        try:
            SmarterValidator.validate_url(url)
            return True
        except SmarterValueError:
            logger.debug("the url is invalid")
            return False

    @staticmethod
    def is_valid_url_path(url_path: str) -> bool:
        """
        Return whether a string can be the path of a url.

        :param url_path: The path.
        :returns: True if it is valid. See :meth:`validate_url_path`.
        """
        logger.debug("%s", url_path)
        try:
            SmarterValidator.validate_url_path(url_path)
            return True
        except SmarterValueError:
            logger.debug("invalid %s", url_path)
            return False

    @staticmethod
    def is_valid_hostname(hostname: str) -> bool:
        """
        Return whether a string is a valid hostname.

        See :meth:`validate_hostname`.

        :param hostname: The hostname.
        :returns: True if it is valid.
        """
        logger.debug("%s", hostname)
        try:
            SmarterValidator.validate_hostname(hostname)
            return True
        except SmarterValueError:
            logger.debug("invalid %s", hostname)
            return False

    @staticmethod
    def is_valid_uuid(uuid: str) -> bool:
        """
        Return whether a string is a UUID in lower case.

        .. code-block:: python

            SmarterValidator.is_valid_uuid("123e4567-e89b-12d3-a456-426614174000")  # True

        :param uuid: The UUID.
        :returns: True if it is valid.
        """
        logger.debug("%s", uuid)
        try:
            SmarterValidator.validate_uuid(uuid)
            return True
        except SmarterValueError:
            logger.debug("invalid %s", uuid)
            return False

    @staticmethod
    def is_valid_cleanstring(v: str) -> bool:
        """
        Return whether a string is a clean string.

        See :meth:`validate_clean_string`.

        :param v: The string.
        :returns: True if it is valid.
        """
        logger.debug("%s", v)
        try:
            SmarterValidator.validate_clean_string(v)
            return True
        except SmarterValueError:
            logger.debug("invalid %s", v)
            return False

    @staticmethod
    def is_valid_url_endpoint(url: str) -> bool:
        """
        Return whether a string is a url path with a leading and a trailing slash.

        See :meth:`validate_url_endpoint`.

        :param url: The path.
        :returns: True if it is valid.
        """
        logger.debug("%s", url)
        try:
            SmarterValidator.validate_url_endpoint(url)
            return True
        except SmarterValueError:
            logger.debug("invalid %s", url)
            return False

    @staticmethod
    def is_api_endpoint(url: str) -> bool:
        """
        Return whether a url is that of an api.

        .. code-block:: python

            SmarterValidator.is_api_endpoint("/api/v1/tests/")         # True
            SmarterValidator.is_api_endpoint("https://api.example.com/x")  # True
            SmarterValidator.is_api_endpoint("/v1/tests/")             # False

        :param url: The url.
        :returns: True if the url contains ``/api/``, or its host contains the api subdomain.
        """
        logger.debug("checking a url")
        if not isinstance(url, str):
            return False

        if "/api/" in url:
            # checks for /api/ in the full url: example.com/api/v1/
            return True

        try:
            if SMARTER_API_SUBDOMAIN in str(SmarterValidator.base_url(url)):
                # checks for api subdomain in base url: api.example.com
                return True
        except SmarterValueError:
            logger.debug("the url is invalid")
            return False

        return False

    # --------------------------------------------------------------------------
    # list helpers
    # --------------------------------------------------------------------------
    @staticmethod
    def validate_url_endpoint(url: str) -> None:
        """
        Validate a url path with a leading and a trailing slash, which may contain placeholders.

        .. code-block:: python

            SmarterValidator.validate_url_endpoint("/api/v1/resources/{id}/")  # None
            SmarterValidator.validate_url_endpoint("/api/v1/resources")  # raises SmarterValueError

        :param url: The path.
        :raises SmarterValueError: If a slash is missing, or the path contains invalid characters.
        """
        logger.debug("%s", url)
        if not re.match(SmarterValidator.VALID_URL_ENDPOINT, url):
            raise SmarterValueError(f"URL endpoint '{url}' contains invalid characters.")
        if not url.startswith("/"):
            raise SmarterValueError(f"Invalid URL endpoint '{url}'. Should start with a leading slash")
        if not url.endswith("/"):
            raise SmarterValueError(f"Invalid URL endpoint '{url}'. Should end with a trailing slash")

    @staticmethod
    def validate_list_of_account_numbers(account_numbers: list[str]) -> None:
        """
        Validate each item of a list with :meth:`validate_account_number`.

        :param account_numbers: The account numbers.
        :raises SmarterValueError: If any item is invalid.
        """
        logger.debug("%s", account_numbers)
        for account_number in account_numbers:
            SmarterValidator.validate_account_number(account_number)

    @staticmethod
    def validate_list_of_domains(domains: list[str]) -> None:
        """
        Validate each item of a list with :meth:`validate_domain`.

        :param domains: The domains.
        :raises SmarterValueError: If any item is invalid.
        """
        logger.debug("%s", domains)
        for domain in domains:
            SmarterValidator.validate_domain(domain)

    @staticmethod
    def validate_list_of_emails(emails: list[str]) -> None:
        """
        Validate each item of a list with :meth:`validate_email`.

        :param emails: The email addresses.
        :raises SmarterValueError: If any item is invalid.
        """
        logger.debug("checking a list of email addresses")
        for email in emails:
            SmarterValidator.validate_email(email)

    @staticmethod
    def validate_list_of_ips(ips: list[str]) -> None:
        """
        Validate each item of a list with :meth:`validate_ip`.

        :param ips: The IPv4 addresses.
        :raises SmarterValueError: If any item is invalid.
        """
        logger.debug("%s", ips)
        for ip in ips:
            SmarterValidator.validate_ip(ip)

    @staticmethod
    def validate_list_of_ports(ports: list[str]) -> None:
        """
        Validate each item of a list with :meth:`validate_port`.

        :param ports: The port numbers.
        :raises SmarterValueError: If any item is invalid.
        """
        logger.debug("%s", ports)
        for port in ports:
            SmarterValidator.validate_port(port)

    @staticmethod
    def validate_list_of_urls(urls: list[str]) -> None:
        """
        Validate each item of a list with :meth:`validate_url`.

        :param urls: The urls.
        :raises SmarterValueError: If any item is invalid.
        """
        logger.debug("checking a list of urls")
        for url in urls:
            SmarterValidator.validate_url(url)

    @staticmethod
    def validate_list_of_uuids(uuids: list[str]) -> None:
        """
        Validate each item of a list with :meth:`validate_uuid`.

        :param uuids: The UUIDs.
        :raises SmarterValueError: If any item is invalid.
        """
        logger.debug("%s", uuids)
        for uuid in uuids:
            SmarterValidator.validate_uuid(uuid)

    # --------------------------------------------------------------------------
    # utility helpers
    # --------------------------------------------------------------------------
    @staticmethod
    def base_domain(url: str) -> Optional[str]:
        """
        Return the host of a url, including its port.

        .. code-block:: python

            SmarterValidator.base_domain("https://example.com/path/")  # "example.com"

        :param url: The url.
        :returns: The host, or None if the url is empty.
        :raises SmarterValueError: If the url is invalid.
        """
        logger.debug("checking a url")
        if not url:
            return None
        base_url = SmarterValidator.base_url(url)
        if not base_url:
            return None
        base_url = base_url.replace("http://", "").replace("https://", "")
        return base_url.rstrip("/")

    @staticmethod
    def base_url(url: str) -> Optional[str]:
        """
        Return the scheme and host of a url, with a trailing slash.

        .. code-block:: python

            SmarterValidator.base_url("https://example.com/path/")  # "https://example.com/"

        :param url: The url.
        :returns: The base url, or None if the url is empty.
        :raises SmarterValueError: If the url is invalid.
        """
        logger.debug("checking a url")
        if not url:
            return None
        SmarterValidator.validate_url(url)
        parsed_url = urlparse(url)
        unparsed_url = urlunparse((parsed_url.scheme, parsed_url.netloc, "", "", "", ""))
        return SmarterValidator.trailing_slash(unparsed_url)

    @staticmethod
    def trailing_slash(url: str) -> Optional[str]:
        """
        Append a slash to a url, unless it already ends with one.

        :param url: The url.
        :returns: The url, or None if it is empty.
        """
        logger.debug("checking a url")
        if not url:
            return None
        return url if url.endswith("/") else url + "/"

    @staticmethod
    def leading_slash(path: str) -> Optional[str]:
        """
        Prepend a slash to a path, unless it already begins with one.

        :param path: The path.
        :returns: The path, or None if it is empty.
        """
        logger.debug("%s", path)
        if not path:
            return None
        return path if path.startswith("/") else "/" + path

    @staticmethod
    def urlify(url: str, scheme: Optional[str] = None, environment: str = SmarterEnvironments.LOCAL) -> str:
        """
        Convert a host or url to a url with a scheme and a trailing slash.

        If the scheme is missing, ``http`` is added in the local environment, and ``https`` in all others.

        .. code-block:: python

            SmarterValidator.urlify("example.com")                                        # "http://example.com/"
            SmarterValidator.urlify("example.com", environment=SmarterEnvironments.PROD)  # "https://example.com/"

        :param url: The host or url.
        :param scheme: Deprecated. The value is validated but otherwise ignored.
        :param environment: The environment, which determines the default scheme.
        :returns: The url.
        :raises SmarterValueError: If the url is empty or invalid, or the scheme is neither ``http`` nor ``https``.
        """
        logger.debug("checking a url")
        if not url:
            raise SmarterValueError("URL cannot be empty")
        if scheme:
            warnings.warn("scheme is deprecated and will be removed in a future release.", DeprecationWarning)
        if scheme and scheme not in ["http", "https"]:
            SmarterValidator.raise_error(f"Invalid scheme {scheme}. Should be one of ['http', 'https']")
        scheme = "http" if environment == SmarterEnvironments.LOCAL else "https"
        if "://" not in url:
            url = f"{scheme}://{url}"
        # A url that already has a scheme keeps it, and its query string.
        retval = SmarterValidator.trailing_slash(url)
        if not retval:
            raise SmarterValueError(f"Invalid URL {url}")
        SmarterValidator.validate_url(retval)
        if not retval.endswith("/"):
            retval += "/"
        return retval

    @staticmethod
    def raise_error(msg: str) -> None:
        """
        Raise a ``SmarterValueError``.

        :param msg: The error message.
        :raises SmarterValueError: Always.
        """
        raise SmarterValueError(msg)

    @staticmethod
    def validate_no_spaces(value: str) -> None:
        """
        Validate that a string doesn't contain spaces.

        :param value: The string.
        :raises SmarterValueError: If the string contains a space.
        """
        if " " in value:
            raise SmarterValueError(f"Value must not contain spaces: {value}")
