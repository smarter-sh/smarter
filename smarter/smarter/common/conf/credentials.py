"""
Which settings are credentials, and which kinds of pod may hold each one (ADR-038, phase 3).

Every pod used to read one Secret with every credential, though most use few of them. Each credential now says
which kinds of pod (``SERVICE_TYPE``, :attr:`smarter.common.const.SmarterKubernetesPodKinds.all`) use it, with :class:`HeldBy` in its annotation:

.. code-block:: python

    github_token: Annotated[Optional[SecretStr], HeldBy(SmarterKubernetesPodKinds.API, SmarterKubernetesPodKinds.WORKER)] = Field(...)

- Every setting whose type is ``SecretStr`` is a credential, and must say who holds it, even nobody
  (``HeldBy()``): a test fails otherwise. Deriving the credentials from the type, rather than marking each one,
  means that a new ``SecretStr`` setting can't be left out.
- The Helm chart gives each pod only its own credentials, from ``helm/charts/smarter/files/credentials.json``,
  which :func:`credential_holders_by_variable` writes (``make chart-credentials``).
- When a pod starts, :meth:`smarter.common.conf.settings.Settings.check_pod_credentials` reports each credential
  it was given but doesn't use (:func:`forbidden_credentials`). The tool worker and the Extension worker, which
  run code that the platform doesn't control (ADR-038, issue #1077), refuse to start instead
  (:meth:`~smarter.common.conf.settings.Settings.check_restricted_worker_credentials`): they hold no credential
  but their own Redis user's password.
- The converse holds too (ADR-007, "Sensitive values"): a setting whose name or value says it is a credential is
  a ``SecretStr``, which :func:`misdeclared_credentials` checks, so that a credential added as ``str`` can't be
  printed in full by the settings dump.
"""

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Optional, get_args
from urllib.parse import urlsplit

from pydantic import AliasChoices, BaseModel, SecretStr
from pydantic.fields import FieldInfo

from smarter.common.conf.env import is_missing_value
from smarter.common.const import SmarterKubernetesPodKinds

ENVIRONMENT_PREFIX = "SMARTER_"
"""The prefix of a setting's environment variable, as ``Settings.model_config``'s ``env_prefix``."""


@dataclass(frozen=True)
class HeldBy:
    """
    Marks a credential with the kinds of pod that may hold it.

    :param pods: The kinds of pod, from :attr:`smarter.common.const.SmarterKubernetesPodKinds.all`. None: no pod uses the credential, e.g. a setting
        that nothing reads yet.
    """

    pods: frozenset[str]

    def __init__(self, *pods: str):
        object.__setattr__(self, "pods", frozenset(pods))


def is_credential(field: FieldInfo) -> bool:
    """
    Return whether a setting is a credential: its type is ``SecretStr``, or ``Optional[SecretStr]``.

    :param field: The setting's field.
    :returns: True for a credential.
    """
    annotation = field.annotation
    if annotation is SecretStr:
        return True
    retval = SecretStr in get_args(annotation)
    return retval


CREDENTIAL_NAME_WORDS = frozenset({"password", "passwd", "secret", "token", "credential", "credentials", "dsn"})
"""The words of a setting's name, split at underscores, that say it is a credential, e.g. ``subsystem_smtp_password``."""

NOT_CREDENTIALS: dict[str, str] = {
    "app_llmtool_extension_registry_public_key": "the Ed25519 public key that verifies the registry's index: public",
}
"""The settings whose name says credential but which aren't, each with the reason.

Keep it short.
"""


def is_named_like_a_credential(name: str) -> bool:
    """
    Return whether a setting's name says it is a credential (ADR-007, "Sensitive values").

    A name says so when one of its words is in :data:`CREDENTIAL_NAME_WORDS`, or when it ends with ``_key``, e.g.
    ``django_secret_key``, ``account_manager_api_key`` or ``aws_secret_access_key``. Whole words only, so that
    ``llm_default_max_tokens`` and ``bootstrap_secrets_dir`` don't count.

    :param name: The setting's name.
    :returns: True if the name says credential.
    """
    words = name.split("_")
    for word in words:
        if word in CREDENTIAL_NAME_WORDS:
            return True
    ends_with_key = name.endswith("_key")
    return ends_with_key


def holds_text(field: FieldInfo) -> bool:
    """
    Return whether a setting's value can be plain text: its type is ``str``, or a union with ``str``.

    A credential is text, so a ``bool`` or an ``int`` named like one, e.g. ``app_secret_enable``, the switch of the
    Secret resource's app, isn't one.

    :param field: The setting's field.
    :returns: True if the value can be a ``str``.
    """
    annotation = field.annotation
    if annotation is str:
        return True
    retval = str in get_args(annotation)
    return retval


def embeds_password(value: object) -> bool:
    """
    Return whether a setting's value is a url with a password in it, e.g. ``redis://user:password@host:6379``.

    :param value: The setting's value, of any type.
    :returns: True if the value is a url whose user info has a password.
    """
    if value is None:
        return False
    if isinstance(value, SecretStr):
        return False
    text = str(value)
    if "://" not in text:
        return False
    try:
        password = urlsplit(text).password
    except ValueError:
        return False
    retval = bool(password)
    return retval


def misdeclared_credentials(settings_class: type[BaseModel], settings: Optional[BaseModel] = None) -> list[str]:
    """
    Return the settings that should be a ``SecretStr`` but aren't (ADR-007, "Sensitive values").

    A ``SecretStr`` is masked in ``repr()``, in the settings dump and in a validation error, so a credential declared
    as ``str`` would be logged in full. A setting should be one when:

    - its name says credential (:func:`is_named_like_a_credential`), its type can be text (:func:`holds_text`), and
      it isn't in :data:`NOT_CREDENTIALS`; or
    - its default, or its value in ``settings``, is a url that embeds a password (:func:`embeds_password`).

    :param settings_class: The settings' class, e.g. :class:`smarter.common.conf.Settings`.
    :param settings: An instance whose values are checked for urls with passwords too, or None for the defaults only.
    :returns: The names of the settings, sorted.
    """
    misdeclared = []
    for name, field in settings_class.model_fields.items():
        if is_credential(field):
            continue
        if name in NOT_CREDENTIALS:
            continue
        named_like_one = is_named_like_a_credential(name)
        if named_like_one and holds_text(field):
            misdeclared.append(name)
            continue
        if embeds_password(field.default):
            misdeclared.append(name)
            continue
        if settings is not None:
            value = getattr(settings, name, None)
            if embeds_password(value):
                misdeclared.append(name)
    return sorted(misdeclared)


def credential_holders(field: FieldInfo) -> Optional[frozenset[str]]:
    """
    Return the kinds of pod that may hold a credential, from the :class:`HeldBy` in its annotation.

    :param field: The setting's field.
    :returns: The kinds of pod, or None if the credential doesn't say.
    """
    for marker in field.metadata:
        if isinstance(marker, HeldBy):
            return marker.pods
    return None


def may_hold(field: FieldInfo, pod_kind: str) -> bool:
    """
    Return whether a kind of pod may hold a credential.

    A credential that doesn't say may be held by none.

    :param field: The setting's field.
    :param pod_kind: The kind of pod, e.g. ``worker``.
    :returns: True if it may.
    """
    holders = credential_holders(field)
    if holders is None:
        return False
    return pod_kind in holders


def restricted_workers_may_hold(field: FieldInfo) -> bool:
    """
    Return whether the tool worker and the Extension worker may hold a credential: their own Redis user's password.

    :param field: The setting's field.
    :returns: True if both may.
    """
    tools_may = may_hold(field, SmarterKubernetesPodKinds.WORKER_TOOLS)
    extensions_may = may_hold(field, SmarterKubernetesPodKinds.WORKER_EXTENSIONS)
    return tools_may and extensions_may


def environment_variables(name: str, field: FieldInfo) -> list[str]:
    """
    Return the environment variables that a setting is read from: its ``validation_alias``, or ``SMARTER_<NAME>``.

    :param name: The setting's name, e.g. ``subsystem_smtp_password``.
    :param field: The setting's field.
    :returns: The variables' names, e.g. ``["SMARTER_SUBSYSTEM_SMTP_PASSWORD"]``.
    """
    alias = field.validation_alias
    if isinstance(alias, str):
        return [alias]
    if isinstance(alias, AliasChoices):
        names = [choice for choice in alias.choices if isinstance(choice, str)]
        return names
    variable = f"{ENVIRONMENT_PREFIX}{name.upper()}"
    return [variable]


def is_given(environ: Mapping[str, str], variables: list[str]) -> bool:
    """
    Return whether the environment sets one of a credential's variables to a value, not empty and not a placeholder.

    :param environ: The process's environment.
    :param variables: The credential's variables.
    :returns: True if one has a value.
    """
    for variable in variables:
        text = environ.get(variable, "")
        if text.strip() and not is_missing_value(text):
            return True
    return False


def forbidden_credentials(
    settings: BaseModel, environ: Mapping[str, str], pod_kind: str = SmarterKubernetesPodKinds.WORKER_TOOLS
) -> list[str]:
    """
    Return the names of the credentials that a kind of pod was given, but doesn't use.

    A credential counts only if the process's environment sets one of its variables to a value. A value that the
    settings derive themselves, e.g. a generated Fernet key or the local environment's default database
    password, is not one that the worker was given, and doesn't count. Names only: never a value.

    :param settings: The settings.
    :param environ: The process's environment, e.g. ``os.environ``.
    :param pod_kind: The kind of pod, e.g. ``worker``. The tool worker's by default.
    :returns: The settings' names, sorted, or an empty list.
    """
    retval: list[str] = []
    for name, field in type(settings).model_fields.items():
        if not is_credential(field):
            continue
        if may_hold(field, pod_kind):
            continue
        if is_given(environ, environment_variables(name, field)):
            retval.append(name)
    retval.sort()
    return retval


def credential_holders_by_variable(settings_class: type[BaseModel]) -> dict[str, list[str]]:
    """
    Map each credential's environment variables to the kinds of pod that may hold it: what the Helm chart reads.

    ``make chart-credentials`` writes it to ``helm/charts/smarter/files/credentials.json``, and a test fails when
    that file is out of date. The chart gives each pod's Secret only the variables that name its kind.

    :param settings_class: The settings' class, :class:`smarter.common.conf.settings.Settings`.
    :returns: Each variable, sorted, and its pod kinds, sorted. A credential that no pod holds maps to an empty list.
    """
    retval: dict[str, list[str]] = {}
    for name, field in settings_class.model_fields.items():
        if not is_credential(field):
            continue
        holders = credential_holders(field) or frozenset()
        pods = sorted(holders)
        for variable in environment_variables(name, field):
            retval[variable] = pods
    sorted_retval = dict(sorted(retval.items()))
    return sorted_retval


CHART_CREDENTIALS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "credentials.json")
"""
The committed map of each credential's environment variables to the kinds of pod that hold it.

``manage.py export_chart_credentials`` writes it, and ``make chart-credentials`` copies it to the Helm chart, as
``helm/charts/smarter/files/credentials.json``, which the chart reads to build each pod's Secret. A test fails
when it doesn't match the settings, and the chart's tests when the chart's copy doesn't match it.
"""


def render_chart_credentials(settings_class: type[BaseModel]) -> str:
    """
    Return the text of :data:`CHART_CREDENTIALS_PATH`: :func:`credential_holders_by_variable`, as JSON.

    :param settings_class: The settings' class, :class:`smarter.common.conf.settings.Settings`.
    :returns: The JSON, indented, with a trailing newline, so that a change is a readable diff.
    """
    holders = credential_holders_by_variable(settings_class)
    text = json.dumps(holders, indent=2) + "\n"
    return text


def write_chart_credentials(settings_class: type[BaseModel], path: str = CHART_CREDENTIALS_PATH) -> str:
    """
    Write :func:`render_chart_credentials` to a file.

    :param settings_class: The settings' class.
    :param path: The file, :data:`CHART_CREDENTIALS_PATH` by default.
    :returns: The file's path.
    """
    text = render_chart_credentials(settings_class)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


__all__ = [
    "CHART_CREDENTIALS_PATH",
    "CREDENTIAL_NAME_WORDS",
    "ENVIRONMENT_PREFIX",
    "HeldBy",
    "NOT_CREDENTIALS",
    "credential_holders",
    "credential_holders_by_variable",
    "embeds_password",
    "environment_variables",
    "forbidden_credentials",
    "holds_text",
    "is_given",
    "is_credential",
    "is_named_like_a_credential",
    "may_hold",
    "misdeclared_credentials",
    "render_chart_credentials",
    "restricted_workers_may_hold",
    "write_chart_credentials",
]
