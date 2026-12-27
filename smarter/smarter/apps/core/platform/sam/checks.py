"""
The system checks of the kinds of manifest: each has a broker, and the feature flags make sense together.

An operator can turn off almost any part of Smarter with an environment variable. Some combinations can't work. An
LLMClient refers to its Provider, so if Providers are off while LLMClients are on, an LLMClient can't be applied. These
checks report such a mistake when somebody runs ``manage.py check``, before a user runs into it.

**What it provides**

- ``smarter.E001``, an error: a kind of manifest has no broker, because no app registered one. The CLI's API can't
  apply, describe or delete such manifests.
- ``smarter.W003``, a warning: a model of an enabled app has a relation to a model of a disabled one. The message names
  both flags.
- ``smarter.W004``, a warning: the tables of a disabled app still have rows. Nobody can read, change or delete them
  through Smarter until the app is enabled again.

**Rules**

- The dependencies between the apps are read from the relations of their models, so nobody has to maintain a list.
- ``smarter.W004`` reads the database, so it runs only with ``manage.py check --database default``.

:class:`~smarter.apps.core.platform.apps.PlatformConfig` imports this module when Django starts, which registers the
checks.

**Where the rest is**

- The flags are in :mod:`smarter.apps.core.platform.sam.apps`, and the brokers in
  :mod:`smarter.apps.core.platform.sam.registry`.
- The check of the platform's services, ``smarter.E002``, is in :mod:`smarter.apps.core.platform.checks`.
"""

from typing import Any, Optional

from django.apps import apps
from django.core.checks import CheckMessage, Tags, register
from django.core.checks import Error as CheckError
from django.core.checks import Warning as CheckWarning
from django.db.models import Model
from smarter_types import SAMApp

from .apps import (
    SAM_APPS,
    app_env_name,
    app_is_enabled,
    app_label,
)
from .registry import unregistered_kinds

DISABLED_DEPENDENCY_ID = "smarter.W003"
"""The id of the warning that an enabled SAM app's model refers to a disabled SAM app's model."""

DISABLED_APP_HAS_ROWS_ID = "smarter.W004"
"""The id of the warning that a disabled SAM app's models still have rows."""

MISSING_BROKER_ID = "smarter.E001"
"""The id of the error that a SAM kind has no registered broker."""


def missing_broker_errors() -> list[CheckMessage]:
    """
    Report each SAM kind that no app registered a broker for.

    :returns: One error per kind without a broker.
    """
    errors: list[CheckMessage] = []
    for kind in unregistered_kinds():
        error = CheckError(
            f"The SAM kind {kind} has no broker: no app registered one.",
            hint="Add the kind's broker to its app's AppConfig.sam_brokers.",
            id=MISSING_BROKER_ID,
        )
        errors.append(error)
    return errors


def sam_app_of_model(model: type[Model]) -> Optional[SAMApp]:
    """
    Return the SAM app that a model belongs to.

    :param model: The model class.
    :returns: The SAM app, or None for a model of a core or third-party app.
    """
    # pylint: disable=protected-access
    model_app_label = model._meta.app_label
    for sam_app in SAM_APPS:
        if app_label(sam_app) == model_app_label:
            return sam_app
    return None


def disabled_dependency_warnings(settings: Any) -> list[CheckMessage]:
    """
    Warn about each relation from an enabled SAM app's model to a disabled SAM app's model.

    :param settings: The settings that hold the flags, normally ``smarter_settings``.
    :returns: One warning per relation.
    """
    warnings: list[CheckMessage] = []
    for sam_app in SAM_APPS:
        if not app_is_enabled(sam_app, settings):
            continue
        app_config = apps.get_app_config(app_label(sam_app))
        for model in app_config.get_models():
            # pylint: disable=protected-access
            for field in model._meta.get_fields(include_hidden=False):
                if not field.is_relation or field.auto_created:
                    continue
                related_model = field.related_model
                if not isinstance(related_model, type):
                    continue
                related_app = sam_app_of_model(related_model)
                if related_app is None or app_is_enabled(related_app, settings):
                    continue
                warning = CheckWarning(
                    f"{model.__name__}.{field.name} refers to {related_model.__name__}, of the {related_app.name} "
                    f"app, which is disabled, while the {sam_app.name} app is enabled.",
                    hint=f"Set {app_env_name(related_app)}=true, or {app_env_name(sam_app)}=false.",
                    obj=model,
                    id=DISABLED_DEPENDENCY_ID,
                )
                warnings.append(warning)
    return warnings


def disabled_app_rows_warnings(settings: Any) -> list[CheckMessage]:
    """
    Warn about each disabled SAM app whose models still have rows.

    :param settings: The settings that hold the flags, normally ``smarter_settings``.
    :returns: One warning per disabled app that has rows.
    """
    warnings: list[CheckMessage] = []
    for sam_app in SAM_APPS:
        if app_is_enabled(sam_app, settings):
            continue
        app_config = apps.get_app_config(app_label(sam_app))
        models_with_rows = []
        for model in app_config.get_models():
            # pylint: disable=protected-access
            if model._meta.proxy or not model._meta.managed:
                continue
            if model._default_manager.exists():
                models_with_rows.append(model.__name__)
        if not models_with_rows:
            continue
        warning = CheckWarning(
            f"The {sam_app.name} app is disabled, but its models still have rows: {', '.join(models_with_rows)}.",
            hint=(
                f"They can't be read, changed or deleted through Smarter until {app_env_name(sam_app)}=true. "
                "Delete them first if they aren't needed."
            ),
            id=DISABLED_APP_HAS_ROWS_ID,
        )
        warnings.append(warning)
    return warnings


@register()
def check_sam_brokers(app_configs: Any = None, **kwargs: Any) -> list[CheckMessage]:
    """
    Report each SAM kind that has no registered broker.

    :param app_configs: The apps to check, or None for all of them. Ignored: the check is about the whole platform.
    :param kwargs: Django's other arguments, unused.
    :returns: The errors.
    """
    return missing_broker_errors()


@register()
def check_sam_app_dependencies(app_configs: Any = None, **kwargs: Any) -> list[CheckMessage]:
    """
    Warn about enabled SAM apps whose models refer to a disabled SAM app's models.

    :param app_configs: The apps to check, or None for all of them. Ignored: the check is about the whole platform.
    :param kwargs: Django's other arguments, unused.
    :returns: The warnings.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.common.conf import smarter_settings

    return disabled_dependency_warnings(smarter_settings)


@register(Tags.database)
def check_disabled_sam_app_rows(app_configs: Any = None, **kwargs: Any) -> list[CheckMessage]:
    """
    Warn about disabled SAM apps whose models still have rows.

    Runs only with ``manage.py check --database``.

    :param app_configs: The apps to check, or None for all of them. Ignored: the check is about the whole platform.
    :param kwargs: Django's, among them ``databases``, which ``--database`` names. The check does nothing without one.
    :returns: The warnings.
    """
    databases = kwargs.get("databases")
    if not databases:
        return []
    # pylint: disable=import-outside-toplevel
    from smarter.common.conf import smarter_settings

    return disabled_app_rows_warnings(smarter_settings)


__all__ = [
    "DISABLED_APP_HAS_ROWS_ID",
    "DISABLED_DEPENDENCY_ID",
    "MISSING_BROKER_ID",
    "check_disabled_sam_app_rows",
    "check_sam_app_dependencies",
    "check_sam_brokers",
    "disabled_app_rows_warnings",
    "disabled_dependency_warnings",
    "missing_broker_errors",
    "sam_app_of_model",
]
