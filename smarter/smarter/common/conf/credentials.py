"""
The settings that are credentials, and the kinds of pod that may hold each one (ADR-038).

A setting of the type ``SecretStr`` is a credential, and its annotation names the kinds of pod that use it:

.. code-block:: python

    github_token: Annotated[Optional[SecretStr], HeldBy(SmarterKubernetesPodKinds.API, SmarterKubernetesPodKinds.WORKER)] = Field(...)

These rules apply:

- Every credential must have a :class:`HeldBy` annotation, which is empty if no pod uses the credential. A unit test
  verifies it.
- The Helm chart gives each pod only the credentials that it may hold. It reads them from
  ``helm/charts/smarter/files/credentials.json``, which ``make chart-credentials`` generates with
  :func:`credential_holders_by_variable`.
- When a pod starts, :meth:`smarter.common.conf.settings.Settings.check_pod_credentials` logs an error for each
  credential that the pod has but may not hold. The tool worker and the Extension worker, which run code that the
  platform doesn't control, don't start in this case. See
  :meth:`~smarter.common.conf.settings.Settings.check_restricted_worker_credentials`.
- A setting whose name or value indicates a credential must be a ``SecretStr``, so that its value is masked in logs
  (ADR-007). :func:`misdeclared_credentials` finds the exceptions.
"""

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Optional, get_args
from urllib.parse import urlsplit

from pydantic import BaseModel, SecretStr
from pydantic.fields import FieldInfo

from smarter.common.const import SmarterKubernetesPodKinds

from .env import environment_variables, is_given


@dataclass(frozen=True)
class HeldBy:
    """
    An annotation that lists the kinds of pod that may hold a credential.

    :param pods: The kinds, from :attr:`smarter.common.const.SmarterKubernetesPodKinds.all`. If there are none, no pod
        may hold the credential.
    """

    pods: frozenset[str]

    def __init__(self, *pods: str):
        """
        Initialize the annotation.

        The dataclass is frozen, so the field is set through ``object``.

        :param pods: The kinds of pod, as separate arguments.
        """
        object.__setattr__(self, "pods", frozenset(pods))


def is_credential(field: FieldInfo) -> bool:
    """
    Return whether a setting is a credential, i.e. whether its type is ``SecretStr`` or ``Optional[SecretStr]``.

    :param field: The field of the setting.
    :returns: True if the setting is a credential.
    """
    annotation = field.annotation
    if annotation is SecretStr:
        return True
    retval = SecretStr in get_args(annotation)
    return retval


CREDENTIAL_NAME_WORDS = frozenset({"password", "passwd", "secret", "token", "credential", "credentials", "dsn"})
"""The words in a setting's name that indicate a credential, e.g. ``subsystem_smtp_password``."""

NOT_CREDENTIALS: dict[str, str] = {
    "app_llmtool_extension_registry_public_key": "the Ed25519 public key that verifies the registry's index: public",
}
"""The settings whose names indicate a credential although they aren't one, with the reason for each."""


def is_named_like_a_credential(name: str) -> bool:
    """
    Return whether the name of a setting indicates a credential.

    This is the case if one of its words is in :data:`CREDENTIAL_NAME_WORDS`, or if it ends with ``_key``, e.g.
    ``aws_secret_access_key``. Only whole words are compared, so ``llm_default_max_tokens`` and
    ``bootstrap_secrets_dir`` don't match.

    :param name: The name of the setting.
    :returns: True if the name indicates a credential.
    """
    words = name.split("_")
    for word in words:
        if word in CREDENTIAL_NAME_WORDS:
            return True
    ends_with_key = name.endswith("_key")
    return ends_with_key


def holds_text(field: FieldInfo) -> bool:
    """
    Return whether the type of a setting is ``str``, or a union that includes ``str``.

    A credential is always text, so a boolean such as ``app_secret_enable`` can't be one, regardless of its name.

    :param field: The field of the setting.
    :returns: True if the value can be a string.
    """
    annotation = field.annotation
    if annotation is str:
        return True
    retval = str in get_args(annotation)
    return retval


def embeds_password(value: object) -> bool:
    """
    Return whether a value is a url that contains a password, e.g. ``redis://user:password@host:6379``.

    :param value: The value of a setting.
    :returns: True if the value contains a password. False for a ``SecretStr``, which is already masked.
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
    Return the settings that should be a ``SecretStr`` but have another type.

    The value of a ``SecretStr`` is masked in ``repr()``, in the settings dump and in validation errors, whereas a
    ``str`` would be logged in full. A setting is misdeclared if one of these conditions is met:

    - Its name indicates a credential (:func:`is_named_like_a_credential`), its value can be text (:func:`holds_text`),
      and it isn't in :data:`NOT_CREDENTIALS`.
    - Its default, or its value in ``settings``, is a url that contains a password (:func:`embeds_password`).

    :param settings_class: The class of the settings, e.g. :class:`smarter.common.conf.Settings`.
    :param settings: An instance whose values are checked for passwords, or None to check only the defaults.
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
    Return the kinds of pod that may hold a credential.

    :param field: The field of the setting.
    :returns: The kinds from the :class:`HeldBy` annotation, or None if there is no annotation.
    """
    for marker in field.metadata:
        if isinstance(marker, HeldBy):
            return marker.pods
    return None


def may_hold(field: FieldInfo, pod_kind: str) -> bool:
    """
    Return whether a kind of pod may hold a credential.

    :param field: The field of the setting.
    :param pod_kind: The kind of pod, e.g. ``worker``.
    :returns: True if the :class:`HeldBy` annotation of the field includes the kind.
    """
    holders = credential_holders(field)
    if holders is None:
        return False
    return pod_kind in holders


def restricted_workers_may_hold(field: FieldInfo) -> bool:
    """
    Return whether both the tool worker and the Extension worker may hold a credential.

    :param field: The field of the setting.
    :returns: True if both may hold it.
    """
    tools_may = may_hold(field, SmarterKubernetesPodKinds.WORKER_TOOLS)
    extensions_may = may_hold(field, SmarterKubernetesPodKinds.WORKER_EXTENSIONS)
    return tools_may and extensions_may


def forbidden_credentials(
    settings: BaseModel, environ: Mapping[str, str], pod_kind: str = SmarterKubernetesPodKinds.WORKER_TOOLS
) -> list[str]:
    """
    Return the credentials that a pod has but may not hold.

    Only credentials that are set in the environment are included, and not values that the settings generate, such as a
    random Fernet key.

    :param settings: The settings.
    :param environ: The environment of the process.
    :param pod_kind: The kind of pod, e.g. ``worker``.
    :returns: The names of the settings, sorted.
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
    Return the kinds of pod that may hold each credential, keyed by environment variable.

    :param settings_class: The class of the settings, :class:`smarter.common.conf.settings.Settings`.
    :returns: The kinds of pod for each variable, both sorted. The list is empty for a credential that no pod may hold.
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
The file that contains the result of :func:`credential_holders_by_variable`.

``manage.py export_chart_credentials`` writes the file, and ``make chart-credentials`` copies it to the Helm chart,
which uses it to create the Secret of each pod. Tests verify that both files are up to date.
"""


def render_chart_credentials(settings_class: type[BaseModel]) -> str:
    """
    Return the content of :data:`CHART_CREDENTIALS_PATH`.

    :param settings_class: The class of the settings, :class:`smarter.common.conf.settings.Settings`.
    :returns: The result of :func:`credential_holders_by_variable` as indented JSON, with a trailing newline.
    """
    holders = credential_holders_by_variable(settings_class)
    text = json.dumps(holders, indent=2) + "\n"
    return text


def write_chart_credentials(settings_class: type[BaseModel], path: str = CHART_CREDENTIALS_PATH) -> str:
    """
    Write the result of :func:`render_chart_credentials` to a file.

    :param settings_class: The class of the settings.
    :param path: The path of the file.
    :returns: The path of the file.
    """
    text = render_chart_credentials(settings_class)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


__all__ = [
    "CHART_CREDENTIALS_PATH",
    "CREDENTIAL_NAME_WORDS",
    "HeldBy",
    "NOT_CREDENTIALS",
    "credential_holders",
    "credential_holders_by_variable",
    "embeds_password",
    "forbidden_credentials",
    "holds_text",
    "is_credential",
    "is_named_like_a_credential",
    "may_hold",
    "misdeclared_credentials",
    "render_chart_credentials",
    "restricted_workers_may_hold",
    "write_chart_credentials",
]
