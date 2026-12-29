# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""
The settings of the platform.

:data:`smarter_settings` is the only instance of :class:`Settings`, which reads and validates the configuration with
`pydantic-settings <https://docs.pydantic.dev/latest/concepts/pydantic_settings/>`__. The value of a setting comes from
the first of these sources that provides one:

1. the arguments of the constructor, which only tests use
2. the environment variable ``SMARTER_<FIELD>``, which can be set in ``.env``
3. the default of the field

.. note::

    A deployment can also override any Django setting with a ``DJANGO_<SETTING>`` environment variable, e.g.
    ``DJANGO_SESSION_COOKIE_AGE=3600``. See :mod:`smarter.settings.utils.overrides`. The exception is
    ``DJANGO_SECRET_KEY``, which ``smarter_settings.django_secret_key`` reads and validates.

.. warning::

    Do not import Django in this package. Django's own settings are derived from these, so they are loaded before Django is set up.
"""

import os
from functools import lru_cache
from typing import Any, get_args

from pydantic import SecretStr, ValidationError, ValidationInfo, field_validator
from pydantic import __version__ as pydantic_version
from pydantic_settings import BaseSettings, SettingsConfigDict

from smarter.common.conf.credentials import forbidden_credentials, may_hold
from smarter.common.conf.env import given_variables, unquoted
from smarter.common.conf.util import field_default
from smarter.common.const import SmarterKubernetesPodKinds, SmarterPodCapabilities
from smarter.common.exceptions import SmarterConfigurationError
from smarter.common.helpers.console_helpers import SmarterFormattedText
from smarter.common.helpers.processes import is_first_worker
from smarter.common.utils import get_diagnostics, recursive_sort_dict
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

from .aws import AwsSettings
from .branding import BrandingSettings
from .cache import CacheSettings
from .database import DatabaseSettings
from .domains import DomainSettings
from .email import EmailSettings
from .features import FeatureSettings
from .integrations import IntegrationSettings
from .llm import LLMSettings
from .platform import (
    PlatformSettings,
)
from .project import ProjectSettings
from .security import SecuritySettings
from .storage import StorageSettings
from .tasks import TaskSettings

logger = logging.getSmarterLogger(__name__)


# pylint: disable=too-many-instance-attributes,too-many-public-methods,too-many-ancestors
class Settings(
    DomainSettings,
    EmailSettings,
    AwsSettings,
    DatabaseSettings,
    PlatformSettings,
    BrandingSettings,
    CacheSettings,
    FeatureSettings,
    IntegrationSettings,
    LLMSettings,
    ProjectSettings,
    SecuritySettings,
    StorageSettings,
    TaskSettings,
    BaseSettings,
):
    """
    Combine all groups of settings, and validate them as a whole.

    Each base class declares one group, e.g. :class:`~smarter.common.conf.settings.email.EmailSettings`. Don't create an
    instance. Use the shared one, ``smarter_settings``:

    .. code-block:: python

        from smarter.common.conf import smarter_settings

        smarter_settings.platform_root_domain  # e.g. "example.com"

    Prefer it to ``django.conf.settings`` where both have a value, because its fields have types, and are documented.
    The settings can't be changed after startup. A credential has the type ``SecretStr``, which doesn't reveal its value
    in the log.

    To add a setting, declare a field in the group to which it belongs, with a docstring, and a validator if an empty
    value must be replaced. The field ``example_timeout`` is read from the environment variable
    ``SMARTER_EXAMPLE_TIMEOUT``.
    """

    model_config = SettingsConfigDict(
        env_prefix="SMARTER_",
        enable_decoding=False,
        populate_by_name=True,
        frozen=True,
        extra="forbid",
        validate_default=True,
    )
    """
    The configuration of the Pydantic model.

    - ``env_prefix``: A field is read from ``SMARTER_<FIELD>``, e.g. ``debug_mode`` from ``SMARTER_DEBUG_MODE``. A field
      with a ``validation_alias`` is read from that variable instead, e.g. ``aws_region`` from ``AWS_REGION``.
    - ``enable_decoding``: Lists are comma-separated strings, which the validators split, and not JSON.
    - ``populate_by_name``: The constructor accepts the name of a field as well as its alias.
    - ``frozen``: The settings are immutable.
    - ``extra``: Unknown fields are an error.
    - ``validate_default``: Defaults are validated too.
    """

    _ready: bool

    @field_validator("*", mode="before")
    @classmethod
    def secret_from_string(cls, v: object, info: ValidationInfo) -> object:
        """
        Remove quotes from a string, and convert the value of a secret to a ``SecretStr``.

        This validator runs before all others, so that no validator or error message can expose a secret. See
        :func:`~smarter.common.conf.env.unquoted`.

        :param v: The input value.
        :param info: The validation context, which identifies the field.
        :returns: The converted value. A value that isn't a string is returned unchanged.
        """
        if not isinstance(v, str):
            return v
        v = unquoted(v)
        field_name = str(info.field_name)
        field = cls.model_fields[field_name]
        if field.annotation is SecretStr or SecretStr in get_args(field.annotation):
            return SecretStr(v)
        return v

    def field_defaults(self) -> SmarterDictType:
        """
        Return the default of each field.

        :returns: The defaults, keyed by field name. For a field with a default factory, the value is the name of the
            factory, e.g. ``<generate_key()>``.
        """
        defaults: SmarterDictType = {}
        for name, field in type(self).model_fields.items():
            if field.default_factory is not None:
                factory_name = getattr(field.default_factory, "__name__", "factory")
                defaults[name] = f"<{factory_name}()>"
                continue
            defaults[name] = field.default
        return defaults

    def __init__(self, **data: Any):
        """
        Read and validate the settings, and log whether this pod is ready.

        The checks include that this kind of pod may hold the credentials that it was given.

        :param data: Settings that take precedence over those of the environment, e.g. in a test.
        """
        super().__init__(**data)
        self._to_json = None
        self._ready = False
        self.check_service_type()
        self.check_restricted_worker_credentials()
        self.check_pod_credentials()
        # __init__ runs before Django configures logging: smarter.lib.logging.configure_startup_logging()
        # gives these lines the usual format. READY is logged by one uvicorn worker per server, and
        # NOT_READY by every process.
        if not self.uses_aws:
            # this kind of pod has no AWS credentials, by design (ADR-038): its ServiceAccount has no
            # IAM role. STS isn't asked, and nothing warns that they are missing.
            self._aws_is_configured = False
        pod = self.pod_description()
        checks = ", ".join(self.readiness_checks())
        # the environment variables that this pod was given for the settings to read, by name, never their
        # values: the converse of what it logs about what it doesn't hold (check_pod_credentials, and the
        # tool worker's ADR-038 startup checks). Logged just before READY.
        given = self.given_environment_variables()
        given_names = ", ".join(given) or "none"
        ready = self.ready()
        log = logger.info
        if ready and not is_first_worker("settings-ready"):
            log = logger.debug
        log("The environment gives smarter_settings %s variable(s) %s: %s.", len(given), pod, given_names)
        if ready:
            status = SmarterFormattedText.text("READY", SmarterFormattedText.BRIGHT_GREEN)
            log("Pydantic version: %s smarter_settings are %s %s: %s (checked).", pydantic_version, status, pod, checks)
        else:
            status = SmarterFormattedText.text("NOT_READY", SmarterFormattedText.DARK_RED)
            logger.warning(
                "Pydantic version: %s smarter_settings are %s %s: %s, see the warnings above.",
                pydantic_version,
                status,
                pod,
                checks,
            )

    def given_environment_variables(self) -> list[str]:
        """
        Return the names of the environment variables that provide values for the settings.

        The names are logged on startup. See :func:`smarter.common.conf.env.given_variables`. The ``DJANGO_*`` variables
        aren't included, and are logged by :mod:`smarter.settings.utils.overrides`.

        :returns: The names, sorted.
        """
        variables = given_variables(type(self), os.environ)
        return variables

    def pod_description(self) -> str:
        """
        Return a description of the kind of pod, for the startup message.

        :returns: The description, e.g. ``for the tool worker``.
        """
        if self.service_type is None:
            return "for an unknown kind of pod (SERVICE_TYPE is not set)"
        label = SmarterKubernetesPodKinds.labels[self.service_type]
        retval = f"for {label}"
        return retval

    def readiness_checks(self) -> list[str]:
        """
        Return a description of each check that is performed on startup, for the startup message.

        For the restricted workers, the check is :meth:`check_restricted_worker_credentials`. For all others, the checks
        are those of :meth:`ready`.

        :returns: The descriptions.
        """
        if self.database_unavailable:
            return ["it holds no credential but its own Redis password and tool-call keys"]
        checks = []
        if not self.environment_is_local:
            checks.append("the root domain")
        if self.uses_aws:
            checks.append("AWS credentials")
        return checks

    @property
    def uses_aws(self) -> bool:
        """
        Whether this kind of pod calls AWS (ADR-038).

        It is True for the kinds in
        :attr:`SmarterPodCapabilities.aws <smarter.common.const.SmarterPodCapabilities.aws>`, and if ``SERVICE_TYPE``
        isn't set, e.g. in ``manage.py shell``. The other kinds have no IAM role, so the settings don't request AWS
        credentials there, nor warn that they are missing.

        :type: bool
        """
        if self.database_unavailable:
            return False
        kind = self.service_type
        if kind is None:
            return True
        return kind in SmarterPodCapabilities.aws

    def aws_unreachable_is_fatal(self) -> bool:
        """
        Return whether the process must not start if AWS is unreachable.

        :attr:`aws_is_configured` is determined only once, on startup. If AWS were unreachable at that moment, a
        deployed pod would permanently use local storage for media and static files, unlike the other pods. Instead, it
        exits and Kubernetes restarts it.

        :returns: True for a deployed pod that uses AWS. False in the local environment, or if ``SERVICE_TYPE`` isn't
            set.
        """
        if self.environment_is_local:
            return False
        if self.service_type is None:
            return False
        return self.uses_aws

    @property
    def sends_email(self) -> bool:
        """
        Whether this kind of pod sends email (ADR-038).

        It is True for the kinds in
        :attr:`SmarterPodCapabilities.email <smarter.common.const.SmarterPodCapabilities.email>`, and if
        ``SERVICE_TYPE`` isn't set, e.g. in ``manage.py shell``. The other kinds have no SMTP settings, and
        :func:`smarter.settings.utils.utils.log_smtp_configuration` doesn't warn about it.

        :type: bool
        """
        if self.database_unavailable:
            return False
        kind = self.service_type
        if kind is None:
            return True
        return kind in SmarterPodCapabilities.email

    def check_service_type(self) -> None:
        """
        Verify that ``SERVICE_TYPE`` is consistent with the other settings.

        Only the tool worker and the Extension worker have no database, and only the Extension worker processes the
        Extensions queue. The check is skipped if ``SERVICE_TYPE`` isn't set.

        :raises SmarterConfigurationError: If the settings are inconsistent.
        """
        kind = self.service_type
        if kind is None:
            return
        restricted = kind in SmarterKubernetesPodKinds.restricted
        if restricted != self.database_unavailable:
            raise SmarterConfigurationError(
                f"SERVICE_TYPE is {kind}, but SMARTER_DATABASE_UNAVAILABLE is {self.database_unavailable}: "
                f"only {' and '.join(SmarterKubernetesPodKinds.restricted)} run without a database."
            )
        if restricted and (kind == "worker-extensions") != self.is_extension_worker:
            raise SmarterConfigurationError(
                f"SERVICE_TYPE is {kind}, but its queue is {self.tool_worker_queue}: "
                "the Extension worker, and only it, takes the Extensions queue."
            )

    def check_restricted_worker_credentials(self) -> None:
        """
        Verify the credentials of the tool worker and the Extension worker.

        These workers run code that the platform doesn't control, which could read any credential in their environment
        (ADR-038). They may hold only the password of their own Redis user, and the encryption keys of their own queue:
        :attr:`app_llmtool_tool_call_encryption_keys` for the tool worker, and
        :attr:`app_llmtool_extension_call_encryption_keys` for the Extension worker. See
        :mod:`smarter.common.conf.credentials`. The check is skipped for all other kinds of pod.

        :raises SmarterConfigurationError: If the worker has any other credential, or doesn't have its encryption keys.
            The message contains only the names of the settings.
        """
        if not self.database_unavailable:
            return
        if self.is_extension_worker:
            kind = SmarterKubernetesPodKinds.WORKER_EXTENSIONS
            keys = self.app_llmtool_extension_call_encryption_keys
            keys_variable = "SMARTER_APP_LLMTOOL_EXTENSION_CALL_ENCRYPTION_KEYS"
        else:
            kind = SmarterKubernetesPodKinds.WORKER_TOOLS
            keys = self.app_llmtool_tool_call_encryption_keys
            keys_variable = "SMARTER_APP_LLMTOOL_TOOL_CALL_ENCRYPTION_KEYS"
        forbidden = forbidden_credentials(self, os.environ, kind)
        if forbidden:
            names = ", ".join(forbidden)
            raise SmarterConfigurationError(
                f"This worker runs code that the platform doesn't control, and must hold no credential but its own "
                f"Redis user's password and its queue's encryption keys (ADR-038). It was given: {names}. Remove "
                "them from its environment."
            )
        if keys is None:
            raise SmarterConfigurationError(
                f"{keys_variable} is not set: this worker can't read the tool calls on its queue, which are "
                "encrypted (issue #1293)."
            )

    def check_pod_credentials(self) -> None:
        """
        Log an error if the pod has credentials that its kind may not hold (ADR-038).

        The pod starts nevertheless, but a later release will prevent it. The message contains only the names of the
        settings. The check is skipped in the local environment, where all services share one ``.env`` file, and if
        ``SERVICE_TYPE`` isn't set. The restricted workers have a stricter check,
        :meth:`check_restricted_worker_credentials`.
        """
        kind = self.service_type
        if kind is None:
            return
        if self.database_unavailable:
            return
        if self.environment_is_local:
            return
        forbidden = forbidden_credentials(self, os.environ, kind)
        if not forbidden:
            return
        logger.error(
            "%s holds credentials that it doesn't use, which a later release will refuse (ADR-038, phase 3): %s. "
            "Remove them from its environment.",
            SmarterKubernetesPodKinds.labels[kind],
            ", ".join(forbidden),
        )

    def ready(self) -> bool:
        """
        Return whether the settings are complete enough for a deployed environment.

        A warning is logged for each of these problems, which don't prevent the platform from starting:

        - The root domain still has its default value. This isn't checked in the local environment.
        - AWS isn't configured, which DNS, TLS certificates and the deployment of LLMClients require. This is checked
          only if :attr:`uses_aws` is True.

        SMTP isn't checked, because the platform logs each email that it can't send. See :attr:`smtp_is_configured`.

        :returns: True if there are no problems.
        """
        retval = True
        default_root_domain = field_default(type(self), "platform_root_domain")
        if self.platform_root_domain == default_root_domain and not self.environment_is_local:
            print(
                SmarterFormattedText.text(
                    "\n"
                    + "=" * 80
                    + "\n[WARNING] ROOT_DOMAIN is set to the default value 'example.com'.\n"
                    + "This is not recommended for production deployments. Please set ROOT_DOMAIN to your actual domain.\n"
                    + "=" * 80
                    + "\n",
                    SmarterFormattedText.DARK_RED,
                )
            )
            logger.warning(
                "ROOT_DOMAIN is set to the default value 'example.com'. This is not recommended for production deployments."
            )
            retval = False

        if self.uses_aws and not self.aws_is_configured:
            print(
                SmarterFormattedText.text(
                    "\n"
                    + "=" * 80
                    + "\n[WARNING] AWS is not configured properly. Some features may not work as expected.\n"
                    + "Smarter uses boto3's default credentials. On Kubernetes, that is the IAM role of the pod's\n"
                    + "ServiceAccount (IRSA: serviceAccount.awsRoleArn in the Helm chart). Locally, it is an AWS\n"
                    + "profile (AWS_PROFILE). A static key pair (AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY) also\n"
                    + "works, but is not recommended.\n"
                    + "=" * 80
                    + "\n",
                    SmarterFormattedText.DARK_RED,
                )
            )
            # aws_credentials_work() has already logged why.
            retval = False

        self._ready = retval
        return self._ready

    def require_django_secret_key(self) -> None:
        """
        Verify that the Django secret key is set, outside of the local environment.

        Without a key, each process generates a random one, so that sessions, password reset tokens and other signed
        values aren't valid in other pods or after a restart. A placeholder is treated as missing, because it is public
        and would allow anyone to forge signed values. In the local environment, a warning is logged instead.

        The check is skipped for the kinds of pod that don't sign values, which aren't given the key. See
        :mod:`smarter.common.conf.credentials`.

        :raises SmarterConfigurationError: If the key is missing.
        """
        if self.django_secret_key_is_set or self.database_unavailable:
            return
        kind = self.service_type
        if kind is not None:
            field = type(self).model_fields["django_secret_key"]
            if not may_hold(field, kind):
                return
        if not self.environment_is_local:
            raise SmarterConfigurationError(
                f"DJANGO_SECRET_KEY is not set. It is required in the {self.environment} environment. "
                "Set DJANGO_SECRET_KEY to a long (50+ characters), random string that is the same for every pod."
            )
        logger.warning("DJANGO_SECRET_KEY is not set. Using a randomized value.")

    @property
    def is_extension_worker(self) -> bool:
        """Whether this process is the Extension worker, i.e. it has no database and processes the Extensions queue."""
        if not self.database_unavailable:
            return False
        is_extensions_queue = self.tool_worker_queue == self.app_extensions_tasks_celery_task_queue
        return is_extensions_queue

    def require_redis_password(self) -> SecretStr:
        """
        Return the Redis password, which is required outside of the local environment.

        Every kind of pod uses Redis. It contains the Celery queues, the RedBeat schedule, the cache and the user
        sessions (ADR-030). In the local environment, :attr:`subsystem_redis_password` defaults to the password in
        docker-compose.

        :returns: The password.
        :raises SmarterConfigurationError: If the password isn't set.
        """
        password = self.subsystem_redis_password
        if password is None:
            raise SmarterConfigurationError(
                f"SMARTER_SUBSYSTEM_REDIS_PASSWORD is not set. It is required in the {self.environment} environment. "
                "On a cluster that smarter-infrastructure built, it is read from the Kubernetes Secret "
                "smarter-redis-password."
            )
        return password

    def to_json(self) -> SmarterDictType:
        """
        Return all settings, with diagnostic information about the process, for debugging.

        Secrets are masked. The defaults are included if ``dump_defaults`` is True, and the names of the environment
        variables if a ``.env`` file was loaded.

        :returns: The settings, sorted by key.
        """

        retval = {
            **get_diagnostics(),
            "smarter_settings": {
                **self.model_dump(),
            },
        }
        if self.dump_defaults:
            retval["defaults"] = self.field_defaults()

        if self.is_using_dotenv_file:
            retval["environment"]["dotenv"] = self.environment_variables

        retval = recursive_sort_dict(retval)
        return retval


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """
    Return the shared settings, and create them on the first call.

    :returns: The settings.
    :raises SmarterConfigurationError: If the configuration is invalid.
    """
    logging.configure_startup_logging()
    try:
        return Settings()
    except ValidationError as e:
        raise SmarterConfigurationError("Invalid configuration: " + str(e)) from e


smarter_settings = get_settings()
"""The settings of the platform, from which all code reads its configuration.

See :class:`Settings`.
"""

__all__ = [
    "smarter_settings",
    "Settings",
    "AwsSettings",
    "BrandingSettings",
    "CacheSettings",
    "DatabaseSettings",
    "DomainSettings",
    "EmailSettings",
    "FeatureSettings",
    "IntegrationSettings",
    "LLMSettings",
    "PlatformSettings",
    "ProjectSettings",
    "SecuritySettings",
    "TaskSettings",
]
