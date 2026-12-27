# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""
Configure the superuser, the encryption keys, the trusted proxies and the rate limits.

These settings protect the platform and its users' data. The most important ones are two keys, both of which an operator
must set in a deployed environment and keep for the lifetime of the platform:

- ``DJANGO_SECRET_KEY`` signs sessions and tokens. If it changes, all users are signed out.
- ``SMARTER_PLATFORM_FERNET_ENCRYPTION_KEY`` encrypts the values of Secrets. If it is lost, they can't be recovered.

To create a value for each of them, run:

.. code-block:: console

    python -c "import secrets; print(secrets.token_urlsafe(64))"
    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

If a key is missing, the process generates a random one, so that a new installation works immediately in local
development. The functions at the beginning of this module generate and validate the keys. No error message contains a
key.
"""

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
"""The secret key that :func:`generated_django_secret_key` generated, or None."""

_generated_fernet_encryption_key: Optional[SecretStr] = None
"""The encryption key that :func:`generated_fernet_encryption_key` generated, or None."""

DATABASE_UNAVAILABLE_VARIABLE = "SMARTER_DATABASE_UNAVAILABLE"
"""The environment variable of ``database_unavailable``."""

SERVICE_TYPE_VARIABLE = "SERVICE_TYPE"
"""The environment variable of ``service_type``."""


def is_tool_worker() -> bool:
    """
    Return whether the process is a worker that has no database.

    Such a worker runs code that the platform doesn't control, and has neither a Django secret key nor a Fernet key
    (ADR-038). The function reads the environment variable, because it is called while the settings are validated,
    before ``database_unavailable`` has a value.

    :returns: True if ``SMARTER_DATABASE_UNAVAILABLE`` is true.
    """
    tool_worker = get_env(DATABASE_UNAVAILABLE_VARIABLE, False)
    return tool_worker


def pod_kind() -> Optional[str]:
    """
    Return the kind of pod in which the process runs.

    The function reads the environment variable, because it is called while the settings are validated, before
    ``service_type`` has a value. It doesn't validate the kind.

    :returns: The kind in lower case, e.g. ``beat``, or None if ``SERVICE_TYPE`` isn't set.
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
    Return whether the Helm chart provides a key to this kind of pod, so that a missing key warrants a warning.

    Each key is available only to the kinds of pod in its :class:`~smarter.common.const.SmarterPodCapabilities` list
    (ADR-038). The others generate a random key. If the kind of pod is unknown, e.g. in ``manage.py shell``, the process
    is expected to have the key.

    :param holders: The kinds of pod that have the key, e.g.
        :attr:`SmarterPodCapabilities.signing <smarter.common.const.SmarterPodCapabilities.signing>`.
    :returns: True if the process is expected to have the key.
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
    Return a random Django secret key, the default of ``django_secret_key``.

    The key is generated once per process, with a warning if :func:`is_given_key` returns True. In a deployed
    environment, the platform doesn't start with a generated key. See :attr:`SecuritySettings.django_secret_key_is_set`.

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
    Return a random Fernet key, the default of ``platform_fernet_encryption_key``.

    The key is generated once per process, with a warning if :func:`is_given_key` returns True. No other process can
    decrypt the Secrets that are encrypted with it.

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
    Verify that a string is a Fernet key: 32 bytes in URL-safe base64.

    :param key: The key.
    :param position: The position of the key in the setting, starting at 1, for the error message.
    :param name: The name of the setting, for the error message.
    :raises SmarterConfigurationError: If the string isn't a Fernet key. The message doesn't contain the key.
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
    Validate a comma-separated list of Fernet keys.

    The first key encrypts, and all keys decrypt. See :class:`cryptography.fernet.MultiFernet`. To rotate a key, insert
    the new one at the beginning, and remove the old one when no message that it encrypted remains.

    :param v: The keys, as a string or a ``SecretStr``.
    :param name: The name of the setting, for the error message.
    :returns: The keys without whitespace, or None if there are none.
    :raises SmarterConfigurationError: If a key isn't a Fernet key. The message doesn't contain the key.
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
    """
    Declare the superuser, the encryption keys, the trusted proxies and the rate limits.

    A key has the type ``SecretStr``, so its value doesn't appear in the log. To use one, call ``get_secret_value()``:

    .. code-block:: python

        from cryptography.fernet import Fernet
        from smarter.common.conf import smarter_settings

        fernet = Fernet(smarter_settings.platform_fernet_encryption_key.get_secret_value())
    """

    platform_admin_username: str = Field(
        "admin",
        description="The username of the platform's superuser, which manage.py initialize_platform creates.",
        examples=["admin"],
        title="Administrator Username",
    )
    """
    The username of the superuser, i.e. the person who administers the entire platform.

    ``manage.py initialize_platform`` creates the superuser. Its option ``--username`` takes precedence.

    Environment variable: ``SMARTER_PLATFORM_ADMIN_USERNAME``

    :type: str
    :default: ``"admin"``
    :raises SmarterConfigurationError: If the value is not a non-empty string.
    """

    @before_field_validator("platform_admin_username")
    def validate_platform_admin_username(cls, v: Optional[str]) -> str:
        """
        Replace an empty :attr:`platform_admin_username` with the default.

        :param v: The value.
        :returns: The username, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a non-empty string.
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
    The password of the superuser and the example users.

    ``manage.py initialize_platform`` creates these users. Its option ``--password`` takes precedence, but exposes the
    password on the command line.

    Environment variable: ``SMARTER_PLATFORM_ADMIN_PASSWORD``

    :type: Optional[SecretStr]
    :default: None
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("platform_admin_password")
    def validate_platform_admin_password(cls, v: Optional[SecretStr]) -> Optional[SecretStr]:
        """
        Convert an empty value or a placeholder of :attr:`platform_admin_password` to None.

        :param v: The value.
        :returns: The password, or None if the value is empty or a placeholder.
        :raises SmarterConfigurationError: If the value is not a SecretStr.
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
    The key that encrypts the values of Secrets in the database: 32 bytes in URL-safe base64.

    Back it up separately from the database. Without the key, neither the platform nor anyone else can decrypt the
    Secrets, and with both, anyone can.

    Environment variable: ``SMARTER_PLATFORM_FERNET_ENCRYPTION_KEY``

    :type: SecretStr
    :default: A random key, which is different in each process. See :func:`generated_fernet_encryption_key`.
    :raises SmarterValueError: If the value isn't a Fernet key.
    """

    @before_field_validator("platform_fernet_encryption_key")
    def validate_platform_fernet_encryption_key(cls, v: Optional[SecretStr]) -> Optional[SecretStr]:
        """
        Verify that :attr:`platform_fernet_encryption_key` is 32 bytes in URL-safe base64.

        :param v: The value.
        :returns: The key, or the default if the value is None.
        :raises SmarterConfigurationError: If the value is not a SecretStr.
        :raises SmarterValueError: If the value isn't a Fernet key.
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
    The Fernet keys that encrypt tool calls and their results in Redis, separated by commas.

    The tool worker, ``smarter-worker-tools``, receives each call in a Celery message, which contains the endpoint, the
    arguments and the decrypted credentials. The keys are separate from :attr:`platform_fernet_encryption_key`, which
    the tool worker doesn't have. Without a key, the tool worker doesn't start, and remote tool calls fail. See
    :mod:`smarter.apps.backoffice.llmtool.runner.encryption`.

    The first key encrypts, and all keys decrypt. See :func:`validated_fernet_keys` for how to rotate a key.
    smarter-infrastructure generates the key of each environment, and ``make`` adds one to ``.env`` in local
    development.

    Environment variable: ``SMARTER_APP_LLMTOOL_TOOL_CALL_ENCRYPTION_KEYS``

    :type: Optional[SecretStr]
    :default: None
    :raises SmarterConfigurationError: If the value contains a string that isn't a Fernet key.
    """

    @before_field_validator("app_llmtool_tool_call_encryption_keys")
    def validate_app_llmtool_tool_call_encryption_keys(cls, v: Optional[object]) -> Optional[SecretStr]:
        """
        Verify each key in :attr:`app_llmtool_tool_call_encryption_keys`.

        :param v: The keys, separated by commas.
        :returns: The keys, or None if the value is empty.
        :raises SmarterConfigurationError: If the value contains a string that isn't a Fernet key.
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
    The Fernet keys that encrypt the tool calls of Extensions and their results in Redis, separated by commas.

    They are the equivalent of :attr:`app_llmtool_tool_call_encryption_keys` for the Extension worker,
    ``smarter-worker-extensions``. The keys are separate, so that neither worker can decrypt the calls of the other.
    Without a key, the Extension worker doesn't start, and remote calls of Extensions fail.

    Environment variable: ``SMARTER_APP_LLMTOOL_EXTENSION_CALL_ENCRYPTION_KEYS``

    :type: Optional[SecretStr]
    :default: None
    :raises SmarterConfigurationError: If the value contains a string that isn't a Fernet key.
    """

    @before_field_validator("app_llmtool_extension_call_encryption_keys")
    def validate_app_llmtool_extension_call_encryption_keys(cls, v: Optional[object]) -> Optional[SecretStr]:
        """
        Verify each key in :attr:`app_llmtool_extension_call_encryption_keys`.

        :param v: The keys, separated by commas.
        :returns: The keys, or None if the value is empty.
        :raises SmarterConfigurationError: If the value contains a string that isn't a Fernet key.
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
    The prefixes of internal IP addresses, separated by commas.

    :class:`smarter.apps.frontoffice.llmclient.middleware.security.SmarterSecurityMiddleware` and the middleware in
    :mod:`smarter.lib.django.middleware` treat requests from these addresses as internal, e.g. those from other pods in
    the Kubernetes cluster.

    Environment variable: ``SMARTER_PLATFORM_INTERNAL_IP_PREFIXES``

    :type: List[str]
    :default: ``["192.168."]``
    :raises SmarterConfigurationError: If the value isn't a list.
    """

    platform_trusted_proxy_depth: int = Field(
        0,
        ge=0,
        description="How many trusted proxies, e.g. a CDN, forward requests to the platform's load balancer. 1 behind CloudFront.",
        title="Trusted Proxy Depth",
    )
    """
    The number of trusted proxies, e.g. a CDN, in front of the platform's load balancer.

    :meth:`~smarter.common.mixins.SmarterMiddlewareMixin.get_client_ip` determines the address of the client from the
    ``X-Forwarded-For`` header. Traefik removes the header of an untrusted sender, and appends the address of the
    sender. Without a proxy, the last entry is therefore the address of the client. Behind CloudFront, which also
    appends an entry, it is the second to last. This setting is the number of entries to skip from the end. The entries
    before the client's address are not trustworthy, because the client can set them.

    Set it to 1 behind CloudFront, with ``client_ip_depth`` in smarter-infrastructure, before the DNS records of the
    platform refer to CloudFront. Otherwise, the address of every client is that of a CloudFront server, and unrelated
    clients share the same rate limits.

    Environment variable: ``SMARTER_PLATFORM_TRUSTED_PROXY_DEPTH``

    :type: int
    :default: 0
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
    The secret that CloudFront sends in the ``X-Smarter-Edge`` header, or several, separated by commas.

    If CloudFront and AWS WAF protect the domains of the platform and the api, clients could bypass them, because the
    load balancer remains accessible from the internet in order to serve LLMClients.
    :class:`~smarter.lib.django.middleware.edge_origin.SmarterEdgeOriginMiddleware` therefore rejects external requests
    to these domains that don't contain the secret, with ``403 Forbidden``. If the setting is None, the middleware
    doesn't check the header.

    smarter-infrastructure generates the secret, and stores it in the Kubernetes Secret ``smarter-edge-origin``, which
    the Helm chart reads. To rotate it, insert the new secret at the beginning and deploy, change the header in
    CloudFront, then remove the old secret.

    Environment variable: ``SMARTER_PLATFORM_EDGE_ORIGIN_SECRETS``

    :type: Optional[SecretStr]
    :default: None
    """

    @before_field_validator("platform_internal_ip_prefixes")
    def validate_platform_internal_ip_prefixes(cls, v: Optional[List[str]]) -> List[str]:
        """
        Split :attr:`platform_internal_ip_prefixes` into a list.

        :param v: A list, or a comma-separated string.
        :returns: The prefixes, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value isn't a list.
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
    The key with which Django signs sessions, cookies and tokens, its ``SECRET_KEY``.

    Anyone who has the key can forge a session. It must be the same in every pod, and is required in a deployed
    environment. See :meth:`~smarter.common.conf.settings.Settings.require_django_secret_key`.

    Environment variable: ``DJANGO_SECRET_KEY``

    :type: Optional[SecretStr]
    :default: A random key, which is different in each process. See :func:`generated_django_secret_key`.
    :raises SmarterConfigurationError: If the value isn't a string.
    """

    @before_field_validator("django_secret_key")
    def validate_secret_key(cls, v: Optional[SecretStr]) -> SecretStr:
        """
        Convert :attr:`django_secret_key` to a ``SecretStr``.

        Its strength is not verified.

        :param v: The value.
        :returns: The key, or the default if the value is None.
        :raises SmarterConfigurationError: If the value isn't a string.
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
    The maximum rate of unauthenticated requests from each IP address, e.g. ``120/minute``.

    It applies to the views of Django REST Framework and to the api of deployed LLMClients, e.g. from a web page that
    embeds Smarter Chat. The platform answers further requests with ``429 Too Many Requests`` and a ``Retry-After``
    header. The value ``none`` disables the limit. See :mod:`smarter.lib.django.throttling`.

    Environment variable: ``SMARTER_APP_API_THROTTLE_RATE_ANON``

    :type: Optional[str]
    :default: ``"120/minute"``
    :raises SmarterConfigurationError: If the value is neither a rate nor ``none``.
    """

    @before_field_validator("app_api_throttle_rate_anon")
    def validate_app_api_throttle_rate_anon(cls, v: Optional[str]) -> Optional[str]:
        """
        Verify that :attr:`app_api_throttle_rate_anon` is a valid rate, or disable the limit.

        :param v: The value.
        :returns: The rate, the default if the value is empty, or None if there is no limit.
        :raises SmarterConfigurationError: If the value is neither a rate nor ``none``.
        """
        return validate_throttle_rate("app_api_throttle_rate_anon", v, field_default(cls, "app_api_throttle_rate_anon"))

    app_api_throttle_rate_user: Optional[str] = Field(
        "600/minute",
        description="The request rate limit of each authenticated user. None disables it.",
        examples=["600/minute", "20/second", "none"],
        title="User Throttle Rate",
    )
    """
    The maximum rate of requests from each authenticated user, e.g. ``600/minute``.

    It applies to the views of Django REST Framework and to the api of deployed LLMClients. The platform answers further
    requests with ``429 Too Many Requests`` and a ``Retry-After`` header. The value ``none`` disables the limit. See
    :mod:`smarter.lib.django.throttling`.

    Environment variable: ``SMARTER_APP_API_THROTTLE_RATE_USER``

    :type: Optional[str]
    :default: ``"600/minute"``
    :raises SmarterConfigurationError: If the value is neither a rate nor ``none``.
    """

    @before_field_validator("app_api_throttle_rate_user")
    def validate_app_api_throttle_rate_user(cls, v: Optional[str]) -> Optional[str]:
        """
        Verify that :attr:`app_api_throttle_rate_user` is a valid rate, or disable the limit.

        :param v: The value.
        :returns: The rate, the default if the value is empty, or None if there is no limit.
        :raises SmarterConfigurationError: If the value is neither a rate nor ``none``.
        """
        return validate_throttle_rate("app_api_throttle_rate_user", v, field_default(cls, "app_api_throttle_rate_user"))

    @property
    def django_secret_key_is_set(self) -> bool:
        """
        Whether a Django secret key is configured.

        It is False if the key is missing, is a placeholder, such as ``SET-ME-IN-helm/...`` in
        ``helm/charts/smarter/values.yaml``, or was generated by :func:`generated_django_secret_key`.

        :type: bool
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
