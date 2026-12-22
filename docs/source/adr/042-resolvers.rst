ADR-042: Resolvers, or How the Core Discovers Code Upstream
===========================================================

Status
------
Accepted. Three resolvers discover upstream code:

- the SAM registry, ``smarter.apps.core.platform.sam.registry``;
- the platform services, ``smarter.apps.core.platform.services``;
- the journal's sources, ``smarter.apps.core.journal.sources``.

``smarter/tests/test_core_layering.py`` fails on any import that the resolvers exist to avoid.

Context
-------
Smarter's Django apps form three layers (:doc:`ADR-041 <041-packageable-core>`): the core (``smarter.lib``,
``smarter.common`` and ``smarter.apps.core``), the back office built on it, and the front office built on both.
Dependencies point downward only, so that each layer can at any time in the future be split safely into an
independent PyPI package, which the layers above it install like any other dependency.

Several of the core's own operations therefore depend on **discovery**: at run time, the core must discover code that
lives upstream, in apps that it never imports and doesn't know exist. These operations require discovery:

- **Discovering brokers.** When a user leaves an account, the account app discovers the broker of each kind of
  resource that the user owns, which knows what still depends on the resource and how to delete it. Every broker
  belongs to an app above.
- **Discovering a Secret resolver.** When a ``User`` manifest takes the user's password from a Secret, the account app
  discovers the code that finds Secrets, which belongs to the secret app, itself built on the account app.
- **Discovering a url.** When the account app serializes a resource, it discovers the url of the resource's detail
  page, which the dashboard defines.
- **Discovering a data source.** When the journal's Celery task completes a journaled response, it discovers the code
  that reconstructs the chat session's thread from a model of the prompt app.

Discovery replaces two things that the core can't do. It can't import the code, which would reverse the direction of
the layers, create circular imports (the secret app already imports the account app's models) and make the core
impossible to publish without every app above it. Nor can it list the code in advance: when a new app adds a SAM kind,
the account app must discover the kind's broker without any change to the account app. Discovery lets the core ask, at
the moment of need, "which installed app provides this?", and get an answer that no import in the core made possible.

Django's own framework relies on discovery by convention. Its admin site finds the models to manage
without importing a single app: `autodiscover()
<https://docs.djangoproject.com/en/stable/ref/contrib/admin/#django.contrib.admin.autodiscover>`__ "attempts to import
an ``admin`` module in each installed application. Such modules are expected to register models with the admin."
Management commands are discovered in the same way: `Django
<https://docs.djangoproject.com/en/stable/howto/custom-management-commands/#module-django.core.management>`__ "will
register a ``manage.py`` command for each Python module in that directory whose name doesn't begin with an
underscore." In both cases the framework defines a convention, each app follows it, and the framework discovers what
the apps offer without ever naming them. Smarter's resolvers apply the same principle to its own layers.

Decision
--------
1. **A resolver discovers upstream code by convention, and calls it by name.** Every resolver in Smarter has the same
   four parts:

   - **A name, owned by the core.** The name is the contract between the layers: a SAM kind (``"Secret"``), a
     service's constant (``RESOLVE_SECRET``) or a journal source's name (``"prompt.chat_history"``). The core defines
     it, together with the arguments and result that the code behind it must honor.
   - **A convention for declaring a provider.** The core defines where an app declares the code that it offers: the
     ``sam_brokers`` and ``services`` attributes of ``SmarterAppConfig``, each a mapping from a name to a dotted path,
     and, for journal sources, a call to ``register_journal_source()`` when the app is ready.
   - **Discovery at startup.** As Django readies each installed app, ``SmarterAppConfig.ready()`` reads the app's
     declarations and records them in the core's registries. After startup, the registries know every provider of
     every name, and the core has imported none of them.
   - **A lookup at the moment of need.** The core asks its registry for a name, and the registry imports the dotted
     path that an app declared for it, with Django's ``import_string()``, the first time that it is asked.

   Every dependency therefore points downward. An upstream app depends on a name and a convention that the core
   publishes, and the core depends on nothing above it. Adding an app that follows the convention requires no change
   to the core: the core discovers it.

2. **Discovery imports nothing.** Because an AppConfig declares dotted paths, which are mere strings, discovering
   a provider never loads its module, and the order in which Django readies its apps is immaterial.
   ``SmarterAppConfig.ready()`` registers each app's ``sam_brokers`` with ``register_brokers()`` and its ``services``
   with ``provide()`` before importing any of the app's own modules. Each registry rejects, with
   ``SmarterConfigurationError``, a name that it does not recognize and a second provider for a name already taken.

3. **A missing provider fails at startup rather than on the first request.** Django's system checks report any SAM
   kind without a broker (``smarter.E001``, in ``smarter.apps.core.platform.sam.checks``) and any service without a
   provider (``smarter.E002``, in ``smarter.apps.core.platform.checks``). Since ``manage.py check``, the development
   server and the test runner all run these checks, a provider omitted from an AppConfig cannot reach a deployment.

4. **Each service is called through a typed accessor.** A lower app never calls ``services.get(RESOLVE_SECRET)``
   directly. It calls ``services.resolve_secret(name, user_profile)``, a function in ``services.py`` that carries the
   service's full signature, so that mypy checks every call exactly as though the provider had been imported. The
   accessor takes its types from the higher apps under ``if TYPE_CHECKING:``, which only type checkers evaluate and
   the layering test disregards. Because the accessor looks the provider up on every call and retains no reference to
   it, a test can patch the provider where it is defined, as it would any other function.

5. **The least indirect mechanism that meets the need is the right one.** In order of preference:

   .. list-table::
      :header-rows: 1

      * - What the lower app needs
        - The mechanism
        - An example
      * - Code that in fact depends on nothing above it
        - Move the code down, into ``smarter/lib`` or the lower app, and import it directly
        - ``manifest_to_yaml``, which needed nothing from the dashboard, now lives in ``smarter.lib.manifest.parsing``
      * - A higher app's model
        - Django's own resolver, ``django.apps.apps.get_model("<app label>", "<Model>")``, or ``get_user_model()``
        - the journal's access to ``account.UserProfile`` and ``account.Charge``
      * - The broker of a SAM kind
        - The SAM registry, ``registry.get_broker(kind)``
        - ``smarter.apps.core.account.utils.leave_account``, which asks each broker what still depends on a departing
          user's resources
      * - Any other function
        - A platform service, called through its accessor
        - ``services.resolve_secret()``, ``services.resource_detail_url()``
      * - Data that the journal's worker reads back later
        - A journal source, ``register_journal_source(name, resolver)``
        - the prompt app's ``prompt.chat_history``
      * - Notice to the higher apps that something has happened, with no reply expected
        - A Django signal, which the higher app receives
        - the account app's ``cache_invalidate``, received by the dashboard

6. **Resolvers serve upward dependencies only.** An app that needs something from a lower layer imports it. A
   resolver introduces a level of indirection, and that cost is justified only where a direct import would point
   upward.

7. **New upward dependencies extend the existing resolvers.** A new service requires a constant, an entry in
   ``SERVICES``, a typed accessor and an entry in the providing app's ``services``. No fourth registry is warranted.

Tracing a resolver in the code
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
An IDE's "go to definition" stops at the lookup, because the lookup is by name; the way through is to follow the name
itself. Consider the Secret that a ``User`` manifest names:

1. **The call.** ``smarter/apps/core/account/manifest/brokers/user/authority.py`` calls
   ``services.resolve_secret(secret_name, self.user_profile)``, beneath a comment that names the providing app.
2. **The accessor.** ``resolve_secret()``, in ``smarter/apps/core/platform/services.py``, obtains the provider with
   ``get(RESOLVE_SECRET)`` and calls it.
3. **The lookup.** ``get()`` reads the provider's dotted path from ``_service_paths`` and returns
   ``import_string(path)``.
4. **The provider.** A search of the apps' ``apps.py`` files for ``RESOLVE_SECRET`` leads to
   ``smarter/apps/core/secret/apps.py``, whose ``services = {RESOLVE_SECRET:
   "smarter.apps.core.secret.utils.resolve_secret"}`` names the code that actually runs.
5. **The registration.** ``SmarterAppConfig.ready()``, in ``smarter/lib/django/apps.py``, passed that mapping to
   ``provide()`` when Django started.

Brokers are traced in the same manner. ``registry.get_broker(kind)``, in
``smarter/apps/core/account/utils/leave_account.py``, consults ``_broker_paths`` in
``smarter/apps/core/platform/sam/registry.py``, which the apps' ``sam_brokers`` populated; a search of the apps'
``apps.py`` files for the kind, such as ``SAMKinds.GUARDRAIL.value``, yields the broker's dotted path. A journal
source is located by its name in a call to ``register_journal_source()``, for instance in
``smarter/apps/backoffice/prompt/journal.py``, which ``PromptConfig.on_ready()`` invokes.

``RESOLVE_SECRET`` illustrates both senses in which the codebase uses the word. The service is a resolver in the sense
of this ADR, since it lets the account app reach the secret app; the function behind it is a name resolver in the
sense of :doc:`ADR-043 <043-name-resolution>`, since it determines which Secret its owner means by a given name.

Remaining Work
~~~~~~~~~~~~~~
- The journal's sources predate the other two resolvers and differ from them in two respects. A source registers a
  function from its app's ``on_ready()`` rather than a dotted path in its AppConfig, and no system check detects a
  source without a provider; a missing source is merely logged, and the value is journaled as unresolved. Moving the
  sources into the AppConfig would bring all three resolvers into line.
- The upward imports that ADR-041 lists under Remaining Work persist. Each will either move to one of the resolvers
  above or move down into the core.

Alternatives Considered
-----------------------
- **Imports inside functions.** They require the core to name every upstream app in advance, which defeats
  discovery. They avert the circular import at load time, but they preserve the dependency, conceal
  it from readers and still prevent the core from being packaged. The layering test counts them accordingly.
- **Dependency injection,** in which the caller passes the higher app's function as an argument. It works where the
  caller is itself a higher app, but the callers here are often lower ones, such as the admin site, a serializer or a
  Celery task, and every intermediate caller would have to pass the function along.
- **Dotted paths in Django's settings,** in the manner of ``AUTH_USER_MODEL`` and ``AUTHENTICATION_BACKENDS``.
  Settings describe a deployment, whereas the identity of a service's provider is a property of the code, constant
  across deployments, and is therefore declared by the providing app in its own AppConfig.
- **Python's entry points** (``importlib.metadata``), the registry through which installed packages offer plugins to
  one another. They become the natural mechanism once the core is published separately (ADR-041), but within a single
  repository they add packaging metadata to no purpose. The AppConfig attributes can be converted to entry points at
  that time without changing any name or lookup.

Consequences
------------
**Positive:**

- Every import in the core points downward, and a test enforces it.
- The core and the apps above it cannot form circular imports, whatever order Django loads them in.
- A forgotten provider fails ``manage.py check``.
- mypy checks each call to a service as rigorously as a direct call.
- Tests patch a provider at the place where it is defined.

**Negative:**

- An IDE cannot navigate from a call to the code that runs; the reader must follow the name, as described above.
- Each call costs a dictionary lookup, and the first an import.
- A service's signature appears twice, in the provider and in the accessor, and nothing verifies that the two agree.
  Only a test that calls the real provider through its accessor detects a mismatch.

Related ADRs
------------
- :doc:`ADR-024: Broker Model <024-broker-model>`
- :doc:`ADR-030: Task Queues <030-task-queues>`
- :doc:`ADR-033: Don't Repeat Yourself <033-dry>`
- :doc:`ADR-041: A Core That Can Be Packaged on Its Own <041-packageable-core>`
- :doc:`ADR-043: Name Resolution <043-name-resolution>`, a different problem that shares the word
