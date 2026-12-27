"""
Feature flags: how an operator turns off the parts of Smarter that an organization doesn't want.

A company may allow its staff to build LLMClients, but not to host LLMs of their own. Its operator sets
``SMARTER_APP_LLMHOST_ENABLE=false``, and the feature is gone, consistently: from the web console, the API and the
command line. This module knows which app each kind of manifest belongs to, which flag controls it, and how to refuse
what is turned off.

**What a disabled app loses**

- Its pages in the web console, its part of the web console's API (``/api/web/``) and its REST API (``/api/v1/``) are
  not mounted. :func:`sam_app_urlpatterns` leaves them out.
- The CLI's API refuses manifests of its kinds. ``smarter apply`` of a Guardrail, for example, fails with an error that
  names the environment variable. See :func:`raise_if_kind_disabled`.
- Its signal receivers are not connected. See :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.

Its database tables and its rows stay as they are, and are available again when the app is enabled.

**What it provides**

- :data:`SAM_APPS` and :func:`sam_app_of_kind` tell which app a kind belongs to, and :func:`app_env_name` which
  environment variable controls the app.
- :func:`app_is_enabled` and :func:`kind_is_enabled` answer whether it is on.
- :func:`raise_if_kind_disabled` refuses a manifest, with :class:`SAMKindDisabledError`.
- :func:`sam_app_urlpatterns` mounts the URLs of the enabled apps, each described by a :class:`SamAppUrls`.
  :func:`reverse_if_enabled` returns a URL only if it is mounted.

**Rules**

- Every flag is true by default.
- The apps in :data:`CORE_APPS` have no flag, because the platform doesn't work without them.
- The apps and their kinds come from :meth:`smarter_types.SAMKinds.apps`, so a new kind needs no change here.
- The flags are read when the server starts. The URLs are built then, so a changed flag needs a restart.

**Where the rest is**

- The flags are settings, in :mod:`smarter.common.conf.settings.features`.
- Contradictory flags are reported by :mod:`smarter.apps.core.platform.sam.checks`.
- Features that an operator can switch while the platform runs are waffle switches, in :mod:`smarter.lib.django.waffle`.
"""

from types import ModuleType
from typing import NamedTuple, Optional

from django.urls import URLResolver, include, path
from smarter_types import SAMApp, SAMKinds

from smarter.common import conf
from smarter.common.conf.settings.features import FeatureSettings
from smarter.common.mixins.helper_mixin import SmarterReadyState
from smarter.common.utils.utils import ENVIRONMENT_VARIABLE_PREFIX
from smarter.lib import logging
from smarter.lib.django.shortcuts import reverse
from smarter.lib.manifest.exceptions import SAMBadRequestError

logger = logging.getSmarterLogger(__name__)


CORE_APPS: frozenset[str] = frozenset({"Account", "Prompt", "SmarterAuthToken"})
"""The apps that the platform doesn't work without, by their names in :meth:`smarter_types.SAMKinds.apps`."""

SAM_APPS: tuple[SAMApp, ...] = tuple(app for app in SAMKinds.apps() if app.name not in CORE_APPS)
"""The apps that have a feature flag, in the order of :meth:`smarter_types.SAMKinds.apps`."""

CORE_KINDS: frozenset[str] = frozenset(
    kind.value for app in SAMKinds.apps() if app.name in CORE_APPS for kind in app.kinds
)
"""The kinds of the core apps, which are always enabled, e.g. ``Account`` and ``Prompt``."""


class SAMKindDisabledError(SAMBadRequestError):
    """
    A user sent a manifest of a kind that the operator of this platform has turned off.

    The manifest may be perfectly valid, and would work on another Smarter platform. :func:`raise_if_kind_disabled`
    raises this error when the CLI's API receives the manifest, before it looks at the rest. The message names the
    environment variable that enables the kind, so that the user knows what to ask the operator for::

        Guardrail manifests are disabled on this platform. Set env `SMARTER_APP_GUARDRAIL_ENABLE=true` to enable them.

    It is a :class:`~smarter.lib.manifest.exceptions.SAMBadRequestError`, so the API answers it like any other request
    that it can't accept.
    """


def app_label(app: SAMApp) -> str:
    """
    Return the Django app label of a SAM app.

    :param app: The app.
    :returns: Its name in lower case, e.g. ``guardrail``.
    """
    return app.name.lower()


def app_setting(app: SAMApp) -> str:
    """
    Return the name of the ``smarter_settings`` flag that enables a SAM app.

    :param app: The app.
    :returns: The flag, e.g. ``app_guardrail_enable``.
    """
    return f"app_{app_label(app)}_enable"


def app_env_name(app: SAMApp) -> str:
    """
    Return the environment variable that sets a SAM app's flag.

    :param app: The app.
    :returns: The variable, e.g. ``SMARTER_APP_GUARDRAIL_ENABLE``.
    """
    return f"{ENVIRONMENT_VARIABLE_PREFIX}{app_setting(app).upper()}"


def app_is_enabled(app: SAMApp, settings: Optional[FeatureSettings] = None) -> bool:
    """
    Return whether a SAM app is enabled.

    :param app: The app.
    :param settings: The settings that hold the flags. Defaults to ``smarter_settings``.
    :returns: The value of the app's flag.
    """
    if settings is None:
        # read at each call, so that a test's patch of conf.smarter_settings applies.
        settings = conf.smarter_settings
    return bool(getattr(settings, app_setting(app)))


APPS_BY_SETTING: dict[str, SAMApp] = {app_setting(app): app for app in SAM_APPS}
"""Each flagged SAM app, by the name of its flag."""

APPS_BY_KIND: dict[str, SAMApp] = {kind.value.lower(): app for app in SAM_APPS for kind in app.kinds}
"""Each flagged SAM app, by each of its kinds in lower case."""


def get_sam_app(setting: str) -> SAMApp:
    """
    Return the SAM app that a flag enables.

    :param setting: The flag, e.g. ``app_guardrail_enable``.
    :returns: The app.
    :raises KeyError: If no SAM app has that flag.
    """
    return APPS_BY_SETTING[setting]


def sam_app_of_kind(kind: str) -> Optional[SAMApp]:
    """
    Return the SAM app that owns a manifest kind.

    :param kind: The kind, in any case, e.g. ``Guardrail`` or ``guardrail``.
    :returns: The app, or None for a core kind, e.g. ``Account``, or an unknown one.
    """
    return APPS_BY_KIND.get(kind.lower())


def kind_is_enabled(kind: str, settings: Optional[FeatureSettings] = None) -> bool:
    """
    Return whether this platform accepts manifests of a kind.

    :param kind: The kind, in any case.
    :param settings: The settings that hold the flags. Defaults to ``smarter_settings``.
    :returns: False if the kind's SAM app is disabled, otherwise True, for core and unknown kinds too.
    """
    app = sam_app_of_kind(kind)
    if app is None:
        return True
    return app_is_enabled(app, settings)


def raise_if_kind_disabled(kind: str, settings: Optional[FeatureSettings] = None) -> None:
    """
    Refuse a manifest kind whose SAM app is disabled.

    :param kind: The kind, in any case.
    :param settings: The settings that hold the flags. Defaults to ``smarter_settings``.
    :raises SAMKindDisabledError: If the kind's app is disabled. Its message names the environment
        variable that enables it.
    """
    app = sam_app_of_kind(kind)
    if app is None or app_is_enabled(app, settings):
        return
    raise SAMKindDisabledError(
        f"{kind} manifests are disabled on this platform. Set env `{app_env_name(app)}=true` to enable them."
    )


def reverse_if_enabled(setting: str, *args: str, urlconf: Optional[str] = None) -> Optional[str]:
    """
    Return the URL of a SAM app's view, or None if the app is disabled and its URLs aren't mounted.

    :param setting: The app's flag, e.g. ``app_guardrail_enable``.
    :param args: The namespaces and the view name, as for :func:`smarter.lib.django.shortcuts.reverse`.
    :param urlconf: The URL configuration to reverse against, or None for the active one.
    :returns: The path of the URL, or None.
    """
    if not app_is_enabled(get_sam_app(setting)):
        return None
    if urlconf is None:
        return reverse(*args)
    return reverse(*args, urlconf=urlconf)


class SamAppUrls(NamedTuple):
    """
    One line in a list of the platform's features: an app's URLs, and the flag that turns them on.

    Smarter mounts the URLs of its resource apps in three places: the pages of the web console, the web console's API
    and the REST API. Each place has a list of these objects, one for each app, and :func:`sam_app_urlpatterns` mounts
    those whose flag is true. A new app is added to a list as one line::

        SamAppUrls("app_guardrail_enable", "Guardrail", "guardrail/", guardrail_urls, guardrail_namespace)

    An app can have several lines with the same flag. The Extension pages, for example, are turned on and off with the
    LLMTool app.

    **Fields**

    - :attr:`setting`: the flag in ``smarter_settings``.
    - :attr:`label`: what the log calls the URLs.
    - :attr:`prefix`: the first part of their path.
    - :attr:`urls`: the module that has the URL patterns.
    - :attr:`namespace`: the first part of the names by which code finds the URLs.
    """

    setting: str
    """The name of the ``smarter_settings`` flag that mounts the urls, e.g. ``app_guardrail_enable``."""

    label: str
    """The urls' name in log messages, e.g. ``Guardrail``."""

    prefix: str
    """The urls' path prefix, e.g. ``guardrail/``."""

    urls: ModuleType
    """The app's urls module."""

    namespace: str
    """The urls' namespace."""


def sam_app_urlpatterns(settings: FeatureSettings, apps_urls: list[SamAppUrls], description: str) -> list[URLResolver]:
    """
    Return the url patterns of the SAM resource apps whose feature flag is true.

    Logs, for each one, whether its urls are mounted, and the environment variable that mounts them
    when they aren't. The log entries are named after the caller, the urlconf whose urls they are,
    e.g. ``smarter.apps.backoffice.api.v1.urls``, rather than after this function.

    :param settings: The settings that hold the flags, normally ``smarter_settings``.
    :param apps_urls: The apps' urls and the flag that mounts each one.
    :param description: What the urls are, in log messages, e.g. ``web console pages``.
    :returns: One ``include()`` per enabled app, in the order of ``apps_urls``.
    """
    patterns: list[URLResolver] = []
    for app_urls in apps_urls:
        app = get_sam_app(app_urls.setting)
        if not app_is_enabled(app, settings):
            logger.info(
                "%s %s is %s. Set env `%s=true` to enable.",
                app_urls.label,
                description,
                SmarterReadyState.NOT_READY,
                app_env_name(app),
                stacklevel=2,
            )
            continue
        patterns.append(path(app_urls.prefix, include(app_urls.urls, namespace=app_urls.namespace)))
        logger.debug("%s %s is %s.", app_urls.label, description, SmarterReadyState.READY, stacklevel=2)
    return patterns


__all__ = [
    "APPS_BY_KIND",
    "APPS_BY_SETTING",
    "CORE_APPS",
    "CORE_KINDS",
    "SAM_APPS",
    "SAMKindDisabledError",
    "SamAppUrls",
    "app_env_name",
    "app_is_enabled",
    "app_label",
    "app_setting",
    "get_sam_app",
    "kind_is_enabled",
    "raise_if_kind_disabled",
    "sam_app_of_kind",
    "sam_app_urlpatterns",
]
