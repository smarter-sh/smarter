"""
The base class of every Smarter Django app's ``AppConfig``.

Each app's ``apps.py`` declares what is particular to it, and :class:`SmarterAppConfig` does the rest:

.. code-block:: python

    class GuardrailConfig(SmarterAppConfig):
        name = "smarter.apps.backoffice.guardrail"
        verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _("Guardrail"))
        enabled_setting = "app_guardrail_enable"

Its :meth:`~SmarterAppConfig.ready` registers the brokers of the app's SAM kinds, its
:attr:`~SmarterAppConfig.sam_brokers` (see :mod:`smarter.apps.core.platform.sam.registry`), and the functions that it
provides to the core apps, its :attr:`~SmarterAppConfig.services` (see :mod:`smarter.apps.core.platform.services`),
imports the app's
:attr:`~SmarterAppConfig.ready_modules`, which connects their signal receivers, and logs that the app is ready. A SAM resource app whose feature flag is false, e.g.
``SMARTER_APP_GUARDRAIL_ENABLE=false``, imports nothing and logs how to enable it. See
:mod:`smarter.apps.core.platform.sam.apps`.
"""

import importlib
from collections.abc import Mapping
from typing import Optional

from django.apps import AppConfig

from smarter.apps.core.platform.sam.apps import (
    app_env_name,
    app_is_enabled,
    get_sam_app,
)
from smarter.apps.core.platform.sam.registry import register_brokers
from smarter.apps.core.platform.services import provide
from smarter.common.conf import smarter_settings
from smarter.common.mixins.helper_mixin import SmarterReadyState
from smarter.common.utils.environment_settings import log_environment_variables
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)


class SmarterAppConfig(AppConfig):
    """
    A Smarter app's configuration: the modules that its :meth:`ready` imports, and its feature flag.

    It doesn't mix in :class:`~smarter.common.mixins.SmarterHelperMixin`, whose ``ready`` property would conflict
    with :meth:`ready`.
    """

    default = False
    """
    Django uses an ``apps.py``'s AppConfig only if it holds exactly one, not counting those whose ``default`` is.

    False. An app's ``apps.py`` imports this class too, so it isn't a default, and each subclass is
    (:meth:`__init_subclass__`).
    """

    def __init_subclass__(cls, **kwargs) -> None:
        """Make each app's subclass the default AppConfig of its ``apps.py``, which this class isn't."""
        super().__init_subclass__(**kwargs)
        cls.default = True

    enabled_setting: Optional[str] = None
    """
    The ``smarter_settings`` flag that enables a SAM resource app, e.g. ``app_guardrail_enable``, or None for a core app,.

    which is always enabled.
    """

    sam_brokers: Mapping[str, str] = {}
    """
    The dotted path of the broker class of each of the app's SAM kinds, by kind, which :meth:`ready` registers.

    Empty for an app that has no SAM kind. See :mod:`smarter.apps.core.platform.sam.registry`.
    """

    services: Mapping[str, str] = {}
    """
    The dotted path of each function that the app provides to the core apps, by its service's name.

    :meth:`ready` registers them. Empty for most apps. See :mod:`smarter.apps.core.platform.services`.
    """

    ready_modules: tuple[str, ...] = ("receivers", "signals")
    """
    The modules that :meth:`ready` imports, which connects their signal receivers.

    A name is relative to the app's
    package, e.g. ``receivers``, unless it is a dotted path from ``smarter.``, e.g. ``smarter.lib.django.checks``.
    """

    def is_enabled(self) -> bool:
        """
        Whether the app is enabled.

        :returns: The value of the app's feature flag, or True for a core app, which has none.
        """
        if self.enabled_setting is None:
            return True
        sam_app = get_sam_app(self.enabled_setting)
        return app_is_enabled(sam_app, smarter_settings)

    def ready_module_name(self, module: str) -> str:
        """
        Return the dotted path of one of :attr:`ready_modules`.

        :param module: The module's name, e.g. ``receivers`` or ``smarter.lib.django.checks``.
        :returns: Its dotted path, e.g. ``smarter.apps.backoffice.guardrail.receivers``.
        """
        if module.startswith("smarter."):
            return module
        return f"{self.name}.{module}"

    def on_ready(self) -> None:
        """Do what is particular to the app, after its modules are imported.

        Does nothing, unless overridden.
        """

    def ready(self) -> None:
        """
        Register the app's brokers and services, then import its modules, which connects their signal receivers.

        The brokers and services are registered even when the app's feature flag is false, so that the cli api can
        name a disabled kind, and refuse it. The modules are imported only when the flag is true.
        """
        register_brokers(self.sam_brokers)
        provide(self.services)
        app_title = str(self.verbose_name)
        if not self.is_enabled():
            sam_app = get_sam_app(str(self.enabled_setting))
            logger.info(
                "%s app is %s. Set env `%s=true` to enable.",
                app_title,
                SmarterReadyState.NOT_READY,
                app_env_name(sam_app),
            )
            return
        for module in self.ready_modules:
            module_name = self.ready_module_name(module)
            importlib.import_module(module_name)
        self.on_ready()
        logger.debug("%s app is %s", app_title, SmarterReadyState.READY)
        # the app's own environment variables, e.g. SMARTER_APP_LLMCLIENT_* for smarter.apps.frontoffice.llmclient:
        # the setting that each sets, or the variable's own value if no setting reads it.
        app_key = self.name.rsplit(".", 1)[-1]
        group = f"APP_{app_key.upper()}"
        log_environment_variables(logger, smarter_settings, group)


__all__ = ["SmarterAppConfig"]
