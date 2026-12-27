Resource Types' Feature Flags
=============================

Each Django app that owns SAM resource kinds, e.g. the guardrail app, which owns the Guardrail kind,
has a feature flag, ``smarter_settings.app_<app>_enable``, set with its ``SMARTER_APP_<APP>_ENABLE``
environment variable. Every flag defaults to true. The apps and their kinds are smarter-types'
:meth:`smarter_types.SAMKinds.apps`, and :data:`~smarter.apps.core.platform.sam.apps.SAM_APPS` is those that have
a flag: every app but the core ones, which the platform doesn't work without. What an operator sees when a flag is false is in
:ref:`Turning resource types off <sam-app-feature-flags>`.

Code that serves an app's resources asks this module whether the app is on, rather than reading the
flag itself:

- a urlconf mounts each app's urls with :func:`~smarter.apps.core.platform.sam.apps.sam_app_urlpatterns`, from
  a table of :class:`~smarter.apps.core.platform.sam.apps.SamAppUrls`, e.g. ``SAM_APP_CONSOLE_URLS`` in
  :mod:`smarter.urls.console`;
- code that links to an app's page reverses it with
  :func:`~smarter.apps.core.platform.sam.apps.reverse_if_enabled`, which returns None while the app is off;
- the cli api calls :func:`~smarter.apps.core.platform.sam.apps.raise_if_kind_disabled` before it brokers a
  manifest, and the commands that apply manifests skip a kind for which
  :func:`~smarter.apps.core.platform.sam.apps.kind_is_enabled` is false;
- each app's AppConfig names its flag in ``enabled_setting``. See
  :doc:`/smarter-framework/developer-reference/smarter-platform`.

A new resource kind is added to its app's ``kinds`` in smarter-types. A new SAM app is added there too,
and gets a flag in :class:`~smarter.common.conf.settings.features.FeatureSettings` and a row in each
urlconf's table. Tests fail until it has all of them.

In a test, :func:`smarter.apps.core.platform.sam.tests.flags.disabled_sam_apps` turns flags off.

.. automodule:: smarter.apps.core.platform.sam.apps
   :members:

System checks
-------------

.. automodule:: smarter.apps.core.platform.sam.checks
   :members:
   :no-index:
