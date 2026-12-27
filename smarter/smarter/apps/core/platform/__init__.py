"""
The Platform app: the foundation that every other Smarter app is built on.

Smarter is divided into some thirty Django apps, and each one is responsible for one thing: LLMClients, Secrets,
Guardrails and so on. They have to behave like one product. A resource has a name and tags whatever its kind, an API
key works in the same way for every endpoint, every list has the same search and pages, and an operator turns off a
feature in the same way whichever feature it is. This app has the code that makes them alike. A developer who writes
a new Smarter app starts here.

The second thing that the app provides is a way for the apps to work together without importing each other. The core
apps, such as the account app, are imported by all the others, so they can't import those in return. When an app starts,
it registers here what it can do for the others, and the core apps look it up.

**What it provides**

- **Starting an app**: :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig` is the base class of every
  app's Django configuration.
- **Resources**: :class:`~smarter.apps.core.platform.models.MetaDataModel` gives a model its name, description, version,
  tags and annotations, and :mod:`~smarter.apps.core.platform.serializers` converts them to JSON.
- **Kinds of manifest**: :mod:`~smarter.apps.core.platform.sam` knows which kinds of Smarter Application Manifest (SAM)
  exist, which of them this platform enables, and which broker handles each one.
- **Services**: :mod:`~smarter.apps.core.platform.services` is the registry of the functions that an app provides to the
  core apps.
- **The API**: :mod:`~smarter.apps.core.platform.api` authenticates a request with a Smarter API key, and has the
  permissions, the parser and the base classes of the public views.
- **The web console**: :mod:`~smarter.apps.core.platform.console` serves its page, and
  :mod:`~smarter.apps.core.platform.pagination` its lists.
- **Django templates**: :mod:`~smarter.apps.core.platform.context_processors` gives them the platform's name, logo and
  contact details.
- **Watching the platform**: :mod:`~smarter.apps.core.platform.signals` announces the start, the end and the failure of
  an API request, and :mod:`~smarter.apps.core.platform.receivers` logs them. :mod:`~smarter.apps.core.platform.checks`
  reports a service that no app provides.

**How it works**

For example, the Guardrail app joins the platform when Django starts:

1. Its ``apps.py`` declares a ``GuardrailConfig``, a subclass of ``SmarterAppConfig``, which names the broker of the
   Guardrail kind and the setting ``app_guardrail_enable``.
2. ``ready()`` registers the broker. The setting is true by default, so it imports the app's signal receivers as well.
3. A user deletes a Guardrail in the Django admin. The admin, which belongs to the account app, calls
   ``services.delete_with_broker()``, and the web console's app, which provides that function, deletes the Guardrail
   with its broker.

**Rules**

- An app registers dotted paths, not classes or functions, so registering imports nothing.
- This app is one of the lowest layers of the core. At run time it imports only one other Smarter app,
  :mod:`smarter.apps.core.annotation`. :doc:`ADR-041 </adr/041-packageable-core>` explains the layers.

**Where the rest is**

- Users, accounts and permissions are in :mod:`smarter.apps.core.account`, and API keys in
  :mod:`smarter.apps.core.drf`.
- The base classes of the manifests' brokers are in :mod:`smarter.apps.core.manifest`.
- The code that depends on no app is in :mod:`smarter.lib` and :mod:`smarter.common`.
"""
