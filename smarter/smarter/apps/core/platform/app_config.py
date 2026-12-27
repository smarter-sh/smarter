"""
The base class of every Smarter app's Django configuration: what happens to an app when the platform starts.

An organization that runs its own Smarter platform may not want all of it. A school that only uses hosted LLMs has no
use for LLM hosts, for example. An operator turns such an app off with one environment variable, and that has to work in
the same way for every app. Each app also has to tell the others what it contributes, such as the broker of its kind of
manifest. :class:`SmarterAppConfig` does both, so an app's ``apps.py`` only declares what is particular to the app.

**How it works**

For example, this is the configuration of the Guardrail app:

.. code-block:: python

    class GuardrailConfig(SmarterAppConfig):
        name = "smarter.apps.backoffice.guardrail"
        verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _("Guardrail"))
        enabled_setting = "app_guardrail_enable"
        sam_brokers = {
            SAMKinds.GUARDRAIL.value: "smarter.apps.backoffice.guardrail.manifest.brokers.guardrail.SAMGuardrailBroker",
        }

When a process starts, Django loads the models of every app, and then calls each configuration's
:meth:`~SmarterAppConfig.ready`:

1. It registers the app's brokers and services, by their dotted paths.
2. If the app is enabled, it imports the app's signal receivers, which connects them, and logs that the app is ready.
3. If an operator has set ``SMARTER_APP_GUARDRAIL_ENABLE=false``, it imports nothing more, and logs which variable
   enables the app.

**Rules**

- Brokers and services are registered even for a disabled app, so that the API can answer that the kind is disabled,
  rather than that it is unknown.
- An ``apps.py`` contains exactly one app configuration. With two, Django would silently use a plain ``AppConfig``, and
  :meth:`~SmarterAppConfig.ready` would never run.

**Where the rest is**

- The registries are :mod:`smarter.apps.core.platform.sam.registry` and :mod:`smarter.apps.core.platform.services`.
- The flags, and what else a disabled app loses, are in :mod:`smarter.apps.core.platform.sam.apps`.
"""

import importlib
from collections.abc import Mapping
from typing import Optional

from django.apps import AppConfig, apps

from smarter.common.conf import smarter_settings
from smarter.common.mixins.helper_mixin import SmarterReadyState
from smarter.common.utils.environment_settings import log_environment_variables
from smarter.lib import logging

from .sam.apps import (
    app_env_name,
    app_is_enabled,
    get_sam_app,
)
from .sam.registry import register_brokers
from .services import provide

logger = logging.getSmarterLogger(__name__)


class SmarterAppConfig(AppConfig):
    """
    Tells Django how to load a Smarter app, and connects the app to the rest of the platform.

    Every Smarter app has a subclass in its ``apps.py``. Django creates one instance in each process, and calls its
    :meth:`ready` once, after the models of every app are loaded. A subclass declares the attributes below, and inherits
    the rest. Most subclasses contain no code.

    **Fields**

    - ``name`` and ``verbose_name``: Django's own, which are the app's module, and its name in the Django admin.
    - :attr:`enabled_setting`: the setting that turns the app off. A core app has none.
    - :attr:`sam_brokers`: the broker of each kind of manifest that the app defines.
    - :attr:`services`: the functions that the app provides to the core apps.
    - :attr:`tool_locator_prefixes`: the resources of the app that an LLM can call as a tool.
    - :attr:`tool_worker_tasks`: the Celery tasks of the app that the tool worker runs.
    - :attr:`ready_modules`: the modules to import at startup, normally the app's signal receivers and signals.

    An app that has more to do at startup overrides :meth:`on_ready`, not :meth:`ready`.

    The class doesn't extend :class:`~smarter.common.mixins.SmarterHelperMixin`, because that mixin has a property named
    ``ready``, which would replace the method that Django calls.
    """

    default = False
    """
    Whether Django may choose this class as an app's configuration: False here, and True for each subclass.

    Django looks for exactly one configuration in an ``apps.py``, and ignores a class whose ``default`` is False. An
    ``apps.py`` that imports this class contains it as well. :meth:`__init_subclass__` sets the attribute of each
    subclass.
    """

    def __init_subclass__(cls, **kwargs) -> None:
        """Make each app's subclass the default AppConfig of its ``apps.py``, which this class isn't."""
        super().__init_subclass__(**kwargs)
        cls.default = True

    enabled_setting: Optional[str] = None
    """
    The ``smarter_settings`` flag that enables the app, e.g. ``app_guardrail_enable``.

    It is None for a core app, which is always enabled.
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

    tool_locator_prefixes: tuple[str, ...] = ()
    """
    The record locator prefixes of the app's resources that an LLM calls as a tool, e.g. ``("mcpclient",)``.

    The usage reports find the charges of tool calls by them: see :func:`all_tool_locator_prefixes`. Empty for most apps.
    """

    tool_worker_tasks: tuple[str, ...] = ()
    """
    The names of the app's Celery tasks that the tool worker, ``smarter-worker-tools``, runs (ADR-038).

    The tool worker runs third parties' code, and registers no other task. Empty for every app but LLMTool. See
    :mod:`smarter.lib.celery_conf`.
    """

    ready_modules: tuple[str, ...] = ("receivers", "signals")
    """
    The modules that :meth:`ready` imports, which connects their signal receivers.

    A name is relative to the app's package, e.g. ``receivers``, unless it is a dotted path from ``smarter.``, e.g.
    ``smarter.lib.django.checks``.
    """

    def is_enabled(self) -> bool:
        """
        Return whether the app is enabled.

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
        """
        Do what is particular to the app, after its modules are imported.

        The base class does nothing. It is called only if the app is enabled.
        """

    def ready(self) -> None:
        """
        Register the app's brokers and services, then import its modules, which connects their signal receivers.

        The brokers and services are registered even if the app's feature flag is false, so that the CLI's API can name
        a disabled kind, and refuse it. The modules are imported only if the flag is true.

        :raises SmarterConfigurationError: If a broker's kind or a service's name is unknown, or already belongs to
            another app.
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


def all_tool_locator_prefixes() -> list[str]:
    """
    Return the record locator prefixes of every resource that an LLM can call as a tool.

    :returns: The :attr:`~SmarterAppConfig.tool_locator_prefixes` of every installed app, disabled ones included, so
        that a report still covers the tools of an app that was disabled later.
    """
    retval: list[str] = []
    for config in apps.get_app_configs():
        if isinstance(config, SmarterAppConfig):
            retval.extend(config.tool_locator_prefixes)
    return retval


__all__ = ["SmarterAppConfig", "all_tool_locator_prefixes"]
