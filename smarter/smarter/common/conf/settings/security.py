# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""The security settings: the superuser, encryption keys, trusted hosts and throttling."""

import base64
import binascii
import os
import warnings
from typing import Annotated, List, Optional

from pydantic import BaseModel, Field, SecretStr, ValidationError

from smarter.common.conf.const import THE_EMPTY_SET
from smarter.common.conf.credentials import HeldBy
from smarter.common.conf.env import get_env, is_missing_value
from smarter.common.conf.util import (
    before_field_validator,
    comma_separated,
    field_default,
    validate_throttle_rate,
)
from smarter.common.const import SmarterKubernetesPodKinds, SmarterPodCapabilities
from smarter.common.exceptions import SmarterConfigurationError, SmarterValueError
from smarter.common.utils.utils import generate_fernet_encryption_key

_generated_django_secret_key: Optional[SecretStr] = None
"""The Django secret key that this process generated, because none was configured, or None."""

_generated_fernet_encryption_key: Optional[SecretStr] = None
"""The Fernet encryption key that this process generated, because none was configured, or None."""

DATABASE_UNAVAILABLE_VARIABLE = "SMARTER_DATABASE_UNAVAILABLE"
"""The environment variable of ``database_unavailable``, which the Helm chart sets for the tool worker only."""

SERVICE_TYPE_VARIABLE = "SERVICE_TYPE"
"""The environment variable of ``service_type``, the kind of pod, which the Helm chart sets on every pod."""


def is_tool_worker() -> bool:
    """
    Whether this process is the tool worker, which is given no Django secret key and no Fernet key, by design (ADR-038).

    The keys' defaults are made while the settings are validated, before ``database_unavailable`` has a
    value, so its environment variable is read directly.

    :returns: True if ``SMARTER_DATABASE_UNAVAILABLE`` is true.
    """
    tool_worker = get_env(DATABASE_UNAVAILABLE_VARIABLE, False)
    return tool_worker


def pod_kind() -> Optional[str]:
    """
    Return the kind of pod that this process runs in, from ``SERVICE_TYPE``, trimmed and in lower case, or None.

    The keys' defaults are made while the settings are validated, before ``service_type`` has a value, so its
    environment variable is read directly. It isn't validated here: ``service_type``'s validator does that.

    :returns: The kind, e.g. ``beat``, or None if ``SERVICE_TYPE`` is not set.
    """
    value = get_env(SERVICE_TYPE_VARIABLE, None)
    if value is None:
        return None
    kind = str(value).strip().lower()
    if not kind:
        return None
    return kind


def is_given_key(holders: List[str]) -> bool:
    """
    Whether this process is a kind of pod that the Helm chart gives a key to, so that a missing key deserves a warning.

    Since ADR-038, each key is given only to the kinds of pod in its :class:`SmarterPodCapabilities` list. The
    others, e.g. Celery Beat, start with a random key of their own, by design. The tool worker
    (:func:`is_tool_worker`) never holds a key. A process of no known kind (``SERVICE_TYPE`` unset, e.g. a local
    script or a ``manage.py shell``) is assumed to hold it.

    :param holders: The kinds of pod that hold the key, e.g. :attr:`SmarterPodCapabilities.signing`.
    :returns: True if this process should have been given the key.
    """
    if is_tool_worker():
        return False
    kind = pod_kind()
    if kind is None:
        return True
    given = kind in holders
    return given


def generated_django_secret_key() -> SecretStr:
    """
    Return a random Django secret key, the same one for the life of the process: the default of ``django_secret_key``.

    It is generated, with a warning, the first time a ``django_secret_key`` isn't configured. Outside of the
    local environment, Smarter refuses to start with it: see :meth:`SecuritySettings.django_secret_key_is_set`.
    The kinds of pod that are never given the key (:func:`is_given_key`), e.g. Celery Beat and the tool worker,
    generate one without a warning.

    :returns: The key.
    """
    global _generated_django_secret_key  # pylint: disable=global-statement
    if _generated_django_secret_key is None:
        if is_given_key(SmarterPodCapabilities.signing):
            warnings.warn(
                "DJANGO_SECRET_KEY is not set. A new secret key will be generated. "
                "This may cause existing sessions and other cryptographic operations to become invalid. "
                "You can safely disregard this warning if this is a new installation or test environment. "
                "Outside of the local environment, Smarter refuses to start without a DJANGO_SECRET_KEY.",
                UserWarning,
            )
        random_key = base64.urlsafe_b64encode(os.urandom(32)).decode()
        _generated_django_secret_key = SecretStr(random_key)
    return _generated_django_secret_key


def generated_fernet_encryption_key() -> SecretStr:
    """
    Return a new Fernet key, the same one for the life of the process: the default of ``platform_fernet_encryption_key``.

    It is generated, with a warning, the first time the key isn't configured. Secrets encrypted with
    it can't be read by another process, or after a restart. The kinds of pod that are never given the key
    (:func:`is_given_key`), e.g. Celery Beat and the tool worker, decrypt nothing, so they generate one without
    a warning.

    :returns: The key.
    """
    global _generated_fernet_encryption_key  # pylint: disable=global-statement
    if _generated_fernet_encryption_key is None:
        if is_given_key(SmarterPodCapabilities.smarter_secrets):
            warnings.warn(
                "PLATFORM_FERNET_ENCRYPTION_KEY is not set. "
                "A new encryption key will be generated. This may cause existing encrypted data to become inaccessible. "
                "You can safely disregard this warning if this is a new installation, test environment or CI-CD process.",
                UserWarning,
            )
        new_key = generate_fernet_encryption_key()
        _generated_fernet_encryption_key = SecretStr(new_key)
    return _generated_fernet_encryption_key


def check_fernet_key(key: str, position: int, name: str) -> None:
    """
    Check that one key is a Fernet key: 32 bytes, in URL-safe base64.

    :param key: The key.
    :param position: Its position in the setting, from 1, for the error message.
    :param name: The setting's name, for the error message.
    :raises SmarterConfigurationError: If it is not a Fernet key. The message never holds the key.
    """
    try:
        decoded_key = base64.urlsafe_b64decode(key)
    except (TypeError, ValueError, binascii.Error) as e:
        # never put the key itself in the message: it is a secret, and errors are logged.
        raise SmarterConfigurationError(f"{name}: key {position} is not URL-safe base64.") from e
    if len(decoded_key) != 32:
        raise SmarterConfigurationError(f"{name}: key {position} is not 32 bytes when decoded.")


def validated_fernet_keys(v: Optional[object], name: str) -> Optional[SecretStr]:
    """
    Validate a list of Fernet keys, separated by commas, as the tool-call encryption keys hold them.

    The first key encrypts, and every key decrypts (:class:`cryptography.fernet.MultiFernet`), so a key is
    rotated by putting a new one first, and removing the old one once no message encrypted with it is left.

    :param v: The keys, as a string or a ``SecretStr``, or empty.
    :param name: The setting's name, for the error message.
    :returns: The keys, with the spaces around each one removed, or None if there are none.
    :raises SmarterConfigurationError: If a key is not a Fernet key. The message never holds a key.
    """
    if v in THE_EMPTY_SET:
        return None
    if isinstance(v, SecretStr):
        v = v.get_secret_value()
    if not isinstance(v, str):
        raise SmarterConfigurationError(f"{name} of type {type(v)} is not a string.")
    keys = []
    for part in v.split(","):
        key = part.strip()
        if key:
            keys.append(key)
    if not keys:
        return None
    for position, key in enumerate(keys, start=1):
        check_fernet_key(key, position, name)
    joined = ",".join(keys)
    retval = SecretStr(joined)
    return retval


class SecuritySettings(BaseModel):
    """The superuser, encryption keys, trusted hosts and request throttling."""

    platform_admin_username: str = Field(
        "admin",
        description="The username of the platform's superuser, which manage.py initialize_platform creates.",
        examples=["admin"],
        title="Administrator Username",
    )
    """
    The username of the platform's superuser.

    ``manage.py initialize_platform`` creates this superuser, unless ``--username`` names
    another. Set it with ``SMARTER_PLATFORM_ADMIN_USERNAME``.

    :type: str
    :default: ``admin`` if it is not set.
    :raises SmarterConfigurationError: If the value is not a non-empty string.
    """

    @before_field_validator("platform_admin_username")
    def validate_platform_admin_username(cls, v: Optional[str]) -> str:
        """Validates the `admin_username` field.

        Args:
            v (Optional[str]): The administrator username to validate.
        Returns:
            str: The validated administrator username.
        """
        if v in THE_EMPTY_SET:
            v = field_default(cls, "platform_admin_username")
        if not isinstance(v, str) or not v:
            raise SmarterConfigurationError(f"admin_username of type {type(v)} is not a non-empty string.")
        return v

    platform_admin_password: Annotated[Optional[SecretStr], HeldBy(SmarterKubernetesPodKinds.JOB_INIT)] = Field(
        None,
        description="The password of the platform's superuser, which manage.py initialize_platform creates.",
        examples=["your-admin-password"],
        title="Administrator Password",
    )
    """
    The password of the platform's superuser.

    ``manage.py initialize_platform`` gives the superuser and the example users this password,
    unless ``--password`` gives another. Set it with ``SMARTER_PLATFORM_ADMIN_PASSWORD``. Reading it from
    the environment keeps it off the command line, and out of the init Job's log.

    :type: Optional[SecretStr]
    :default: None if it is not set.
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("platform_admin_password")
    def validate_platform_admin_password(cls, v: Optional[SecretStr]) -> Optional[SecretStr]:
        """Validates the `admin_password` field.

        Args:
            v (Optional[SecretStr]): The administrator password to validate.
        Returns:
            Optional[SecretStr]: The validated administrator password, or None if it is missing or a placeholder.
        """
        if v in THE_EMPTY_SET:
            v = field_default(cls, "platform_admin_password")
        if is_missing_value(v):
            return None
        if not isinstance(v, SecretStr):
            raise SmarterConfigurationError(f"admin_password of type {type(v)} is not a SecretStr")
        return v

    platform_fernet_encryption_key: Annotated[SecretStr, HeldBy(*SmarterPodCapabilities.smarter_secrets)] = Field(
        default_factory=generated_fernet_encryption_key,
        description="The Fernet encryption key used for encrypting Smarter Secrets data.",
        examples=["gAAAAABh..."],
        title="Fernet Encryption Key",
    )
    """
    The Fernet encryption key used for encrypting Smarter Secrets data.

    This setting provides the key used for symmetric encryption and decryption
    of sensitive data within the platform. The key should be a URL-safe base64-encoded
    32-byte key.

    :type: str
    :default: a key that the process generates, with a warning: see :func:`generated_fernet_encryption_key`
    :raises SmarterConfigurationError: If the value is not a valid Fernet key.
    """

    @before_field_validator("platform_fernet_encryption_key")
    def validate_platform_fernet_encryption_key(cls, v: Optional[SecretStr]) -> Optional[SecretStr]:
        """Validates the `fernet_encryption_key` field.

        Args:
            v (Optional[SecretStr]): The Fernet encryption key value to validate.
        Raises:
            ValueError: If the Fernet encryption key is invalid.
            SmarterValueError: If the Fernet encryption key is not found.

        Returns:
            Optional[str]: The validated Fernet encryption key.
        """

        if v is None:
            return field_default(cls, "platform_fernet_encryption_key")

        if not isinstance(v, SecretStr):
            raise SmarterConfigurationError(f"fernet_encryption_key of type {type(v)} is not a SecretStr.")
        encryption_key = v.get_secret_value()
        try:
            # Decode the key using URL-safe base64
            decoded_key = base64.urlsafe_b64decode(encryption_key)
            # Ensure the decoded key is exactly 32 bytes
            if len(decoded_key) != 32:
                raise ValueError("Fernet key must be exactly 32 bytes when decoded.")
        except (TypeError, ValueError, binascii.Error) as e:
            # never put the key itself in the message: it is a secret, and errors are logged.
            raise SmarterValueError(f"Invalid Fernet encryption key. Error: {e}") from e

        return v

    app_llmtool_tool_call_encryption_keys: Annotated[
        Optional[SecretStr], HeldBy(*SmarterPodCapabilities.tool_calls)
    ] = Field(
        None,
        description=(
            "The Fernet keys that encrypt the tool calls that the tool worker runs, and their results, in Redis. "
            "Comma-separated: the first encrypts, every one decrypts."
        ),
        examples=["key2,key1"],
        title="Tool Call Encryption Keys",
    )
    """
    The Fernet keys that encrypt each tool call that the tool worker, ``smarter-worker-tools``, runs, and its result.

    A remote tool call travels through Redis as a Celery message that holds the call's endpoint, its headers, with
    the decrypted credential, and its arguments, and its result comes back the same way. Encrypted with these keys,
    Redis, its backups and replicas, Celery and Flower see only ciphertext (issue #1293). They are not the
    platform's Fernet key, which the tool worker never holds: it holds these, and nothing else but its Redis
    password. See :mod:`smarter.apps.backoffice.llmtool.runner.encryption`.

    Separated by commas: the first key encrypts, and every one decrypts, so a key is rotated by putting a new one
    first, then removing the old one once the queue holds nothing encrypted with it. smarter-infrastructure
    generates the key once per environment, and ``make`` writes one into ``.env`` locally.

    Set it with ``SMARTER_APP_LLMTOOL_TOOL_CALL_ENCRYPTION_KEYS``.

    :type: Optional[SecretStr]
    :default: None: the tool worker refuses to start, and a remote tool call fails, without it.
    :raises SmarterConfigurationError: If a key is not a Fernet key.
    """

    @before_field_validator("app_llmtool_tool_call_encryption_keys")
    def validate_app_llmtool_tool_call_encryption_keys(cls, v: Optional[object]) -> Optional[SecretStr]:
        """
        Validate ``app_llmtool_tool_call_encryption_keys``.

        :param v: The keys, separated by commas.
        :returns: The keys, or None.
        """
        retval = validated_fernet_keys(v, "app_llmtool_tool_call_encryption_keys")
        return retval

    app_llmtool_extension_call_encryption_keys: Annotated[
        Optional[SecretStr], HeldBy(*SmarterPodCapabilities.extension_calls)
    ] = Field(
        None,
        description=(
            "The Fernet keys that encrypt the Extensions' tool calls that the Extension worker runs, and their "
            "results, in Redis. Comma-separated: the first encrypts, every one decrypts."
        ),
        examples=["key2,key1"],
        title="Extension Call Encryption Keys",
    )
    """
    The Fernet keys that encrypt each Extension's tool call that the Extension worker, ``smarter-worker-extensions``, runs, and its result.

    The same as :attr:`app_llmtool_tool_call_encryption_keys`, for the Extensions' queue, with keys of their own, so
    that neither restricted worker can read the other's calls (issue #1077).

    Set it with ``SMARTER_APP_LLMTOOL_EXTENSION_CALL_ENCRYPTION_KEYS``.

    :type: Optional[SecretStr]
    :default: None: the Extension worker refuses to start, and a remote Extension call fails, without it.
    :raises SmarterConfigurationError: If a key is not a Fernet key.
    """

    @before_field_validator("app_llmtool_extension_call_encryption_keys")
    def validate_app_llmtool_extension_call_encryption_keys(cls, v: Optional[object]) -> Optional[SecretStr]:
        """
        Validate ``app_llmtool_extension_call_encryption_keys``.

        :param v: The keys, separated by commas.
        :returns: The keys, or None.
        """
        retval = validated_fernet_keys(v, "app_llmtool_extension_call_encryption_keys")
        return retval

    platform_internal_ip_prefixes: List[str] = Field(
        ["192.168."],
        description="A list of internal IP prefixes used for security and middleware features.",
        examples=[["192.168.", "10.0."]],
        title="Internal IP Prefixes",
    )
    """
    Supplemental list of internal IP prefixes used in smarter.apps.frontoffice.llmclient.middleware.security.SmarterSecurityMiddleware.

    and smarter.lib.django.middleware security features.

    The default value is based on the default internal IP range used by Kubernetes clusters
    by default unless otherwise configured.

    A list of internal IP prefixes used for security and middleware features.
    This setting defines IP address prefixes that are considered internal to the platform.
    It is used to identify requests originating from trusted internal sources,
    enabling specific security measures and middleware behaviors.

    :type: List[str]
    :default: ``["192.168."]``
    :raises SmarterConfigurationError: If the value is not a list of strings
    """

    platform_trusted_proxy_depth: int = Field(
        0,
        ge=0,
        description="How many trusted proxies, e.g. a CDN, forward requests to the platform's load balancer. 1 behind CloudFront.",
        title="Trusted Proxy Depth",
    )
    """
    How many trusted proxies, e.g. a CDN, forward requests to the platform's load balancer.

    The client's address is read from the ``X-Forwarded-For`` header. Traefik discards that header
    from any sender it doesn't trust, then appends the address that connected to it. So with no
    proxy in front, the header holds one address, the client's. Behind a CDN that Traefik trusts,
    e.g. CloudFront, the CDN appends the address it saw, after whatever the client sent itself,
    and Traefik appends the CDN's. The client's own address is then the second from the right, and
    everything to its left is whatever the client chose to write.

    :meth:`~smarter.common.mixins.SmarterMiddlewareMixin.get_client_ip` reads the entry this many
    places left of the rightmost, or the leftmost when the header is shorter, which is a request
    that didn't come through the proxy. Set it with smarter-infrastructure's ``client_ip_depth``,
    before the platform's DNS points at the CDN: until then, a 0 here behind CloudFront would read
    CloudFront's address, and every client of one edge location would share its rate limits.

    :type: int
    :default: ``0``
    :raises SmarterConfigurationError: If the value is not a non-negative integer.
    """

    platform_edge_origin_secrets: Annotated[Optional[SecretStr], HeldBy(*SmarterPodCapabilities.edge_origin)] = Field(
        None,
        description=(
            "The secret that CloudFront sends in the X-Smarter-Edge header. When set, a request for the platform or "
            "api host without it is refused. Comma-separated: every one is accepted, for a rotation."
        ),
        examples=["new-secret,old-secret"],
        title="Edge Origin Secrets",
    )
    """
    The secret that CloudFront sends to the platform in the ``X-Smarter-Edge`` header (issue #1301).

    When CloudFront and AWS WAF front the platform and api hosts, the load balancer behind them is still
    on the internet, and serves the deployed chatbots. A client that sent those two host names straight
    to it would skip the WAF. So CloudFront adds this secret to every request it forwards, and
    :class:`~smarter.lib.django.middleware.edge_origin.SmarterEdgeOriginMiddleware` refuses, with a 403,
    a request from the internet for either host that doesn't carry it. smarter-infrastructure generates
    the secret, sets it on the distribution, and stores it in the Secret ``smarter-edge-origin``, which
    the Helm chart reads. None, the default, turns the check off.

    To rotate it, put the new secret first, deploy, then change the distribution's header, then remove
    the old one.

    :type: Optional[SecretStr]
    :default: ``None``
    """

    @before_field_validator("platform_internal_ip_prefixes")
    def validate_platform_internal_ip_prefixes(cls, v: Optional[List[str]]) -> List[str]:
        """Validates the `internal_ip_prefixes` field.

        Args:
            v (Optional[List[str]]): The internal IP prefixes value to validate.

        Returns:
            List[str]: The validated internal IP prefixes.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_internal_ip_prefixes")
        v = comma_separated(v)
        if not isinstance(v, list):
            raise SmarterConfigurationError(f"internal_ip_prefixes of type {type(v)} is not a list: {v}")
        return v

    django_secret_key: Annotated[Optional[SecretStr], HeldBy(*SmarterPodCapabilities.signing)] = Field(
        validation_alias="DJANGO_SECRET_KEY",
        default_factory=generated_django_secret_key,
        description="The Django secret key for cryptographic signing.",
        examples=["your-django-secret-key"],
        title="Django Secret Key",
    )
    """
    The Django secret key for cryptographic signing.

    This setting provides the secret key used by Django for cryptographic signing.
    It is essential for maintaining the security of sessions, cookies, and other
    cryptographic operations within the Django framework.

    :type: Optional[str]
    :default: a key that the process generates, with a warning: see :func:`generated_django_secret_key`
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("django_secret_key")
    def validate_secret_key(cls, v: Optional[SecretStr]) -> SecretStr:
        """Validates the `django_secret_key` field.

        Args:
            v (Optional[SecretStr]): The secret key value to validate.
        Returns:
            SecretStr: The validated secret key.
        """
        if v is None:
            return field_default(cls, "django_secret_key")

        if isinstance(v, str):
            try:
                v = SecretStr(v)
            except ValidationError as e:
                raise SmarterConfigurationError("django_secret_key is not a valid SecretStr.") from e

        if not isinstance(v, SecretStr):
            raise SmarterConfigurationError(f"django_secret_key {type(v)} is not a SecretStr.")
        return v

    app_api_throttle_rate_anon: Optional[str] = Field(
        "120/minute",
        description="The request rate limit of each anonymous client, by IP address. None disables it.",
        examples=["120/minute", "10/second", "none"],
        title="Anonymous Throttle Rate",
    )
    """
    The request rate limit of each anonymous client, by IP address.

    Applies to Django REST Framework views and to the apis that a deployed LLMClient serves,
    e.g. the prompt api of a page that embeds Smarter Chat. A client that exceeds it receives
    HTTP 429 Too Many Requests with a ``Retry-After`` header. See :mod:`smarter.apps.core.platform.api.throttling`.

    :type: Optional[str]
    :default: ``"120/minute"``
    :raises SmarterConfigurationError: If the value is not a rate, e.g. ``120/minute``, or ``none``.
    """

    @before_field_validator("app_api_throttle_rate_anon")
    def validate_app_api_throttle_rate_anon(cls, v: Optional[str]) -> Optional[str]:
        """Validates the `throttle_rate_anon` field.

        Args:
            v (Optional[str]): The rate, e.g. ``120/minute``, or ``none`` to disable the throttle.

        Returns:
            Optional[str]: The validated rate, or None if the throttle is disabled.
        """
        return validate_throttle_rate("app_api_throttle_rate_anon", v, field_default(cls, "app_api_throttle_rate_anon"))

    app_api_throttle_rate_user: Optional[str] = Field(
        "600/minute",
        description="The request rate limit of each authenticated user. None disables it.",
        examples=["600/minute", "20/second", "none"],
        title="User Throttle Rate",
    )
    """
    The request rate limit of each authenticated user.

    Applies to Django REST Framework views and to the apis that a deployed LLMClient serves.
    A user who exceeds it receives HTTP 429 Too Many Requests with a ``Retry-After`` header.
    See :mod:`smarter.apps.core.platform.api.throttling`.

    :type: Optional[str]
    :default: ``"600/minute"``
    :raises SmarterConfigurationError: If the value is not a rate, e.g. ``600/minute``, or ``none``.
    """

    @before_field_validator("app_api_throttle_rate_user")
    def validate_app_api_throttle_rate_user(cls, v: Optional[str]) -> Optional[str]:
        """Validates the `throttle_rate_user` field.

        Args:
            v (Optional[str]): The rate, e.g. ``600/minute``, or ``none`` to disable the throttle.

        Returns:
            Optional[str]: The validated rate, or None if the throttle is disabled.
        """
        return validate_throttle_rate("app_api_throttle_rate_user", v, field_default(cls, "app_api_throttle_rate_user"))

    @property
    def django_secret_key_is_set(self) -> bool:
        """
        Return True if a Django secret key was configured.

        A secret key is not configured if it is missing, if it is a placeholder such as
        ``helm/charts/smarter/values.yaml``'s ``SET-ME-IN-helm/...``, or if it is the random
        key that :func:`generated_django_secret_key` generates when ``DJANGO_SECRET_KEY`` is not set.

        Example:
            >>> print(smarter_settings.django_secret_key_is_set)
            True

        See Also:
            - smarter_settings.django_secret_key
            - smarter_settings.require_django_secret_key()
        """
        if is_missing_value(self.django_secret_key):
            return False
        if _generated_django_secret_key is not None and self.django_secret_key is not None:
            generated = _generated_django_secret_key.get_secret_value()
            return self.django_secret_key.get_secret_value() != generated
        return True


__all__ = [
    "SecuritySettings",
    "generated_fernet_encryption_key",
    "generated_django_secret_key",
    "is_given_key",
    "is_tool_worker",
    "pod_kind",
]
