ADR-041: A Core That Can Be Packaged on Its Own
===============================================

Status
------
Accepted. The account app's separation is implemented, and ``smarter/tests/test_core_layering.py`` enforces it.
The rest of the core still has the imports listed under Remaining Work, so it is not yet packaged.

Context
-------
Smarter's Django apps are grouped in three folders: ``smarter.apps.core``, ``smarter.apps.backoffice`` and
``smarter.apps.frontoffice``. The core (accounts, the platform's registries, the journal, secrets, the DRF plumbing,
custom domains, the cloud services layer, the docs) is what every other app is built on, and
``smarter.lib`` and ``smarter.common`` are the framework underneath all of them.

We want to keep the option of publishing ``smarter.lib``, ``smarter.common`` and ``smarter.apps.core`` as a PyPI
package of their own, on which the back office and the front office depend, whenever that becomes useful. The
option lasts only while the boundary holds. In one Django project nothing stops a core module from importing a
higher app, and every such import is a dependency that the package would have to break before it could be released.
The account app had collected many of them (the dashboard, the api app, the secret app, the brokers of most kinds),
and untangling it took a refactoring of its own.

Decision
--------
1. **The core is ``smarter.lib``, ``smarter.common`` and ``smarter.apps.core``.** It imports nothing outside itself
   at run time: no back-office or front-office app, and no module of the Django project (``smarter.settings``,
   ``smarter.urls``, ``smarter.workers``, ``smarter.__version__``). Third-party packages are fine.
2. **Imports go down only**: the front office may import the back office and the core, and the back office may
   import the core. Inside the core, the layering of :doc:`/smarter-framework/developer-reference/smarter-platform`
   applies: annotation, docs, infrastructure, journal and platform are below account, and drf, secret and
   customdomain are above it.
3. **A core module that needs something from a higher app asks for it without importing it**:

   - a broker, through the SAM registry, which each app fills from its ``AppConfig.sam_brokers``
     (``smarter.apps.core.platform.sam.registry``);
   - a function, through a platform service, which an app provides in its ``AppConfig.services``, and the core calls
     through the service's typed accessor (``smarter.apps.core.platform.services``);
   - a SAM kind's model, from the same registry, which returns the one that the kind's broker declares
     (``registry.get_model(kind)``). A model without a kind stays in its app, which provides a service that does the work;
   - an event, with a Django signal that the higher app receives.

   Django's system checks fail when a kind has no broker (``smarter.E001``) or a service has no provider
   (``smarter.E002``), so a missing provider is found when the platform starts, not when the code runs.
4. **A function that needs nothing from a higher app is no service.** It moves down into the core, as
   ``smarter.lib.manifest.parsing.manifest_to_yaml`` did.
5. **A core Celery task is declared with ``shared_task``**, not with the project's Celery app, and keeps its name
   through its app's ``TASK_NAME_PREFIX`` (:doc:`ADR-030 <030-task-queues>`).
6. **The guard test enforces the rule.** It parses the code, ignores imports under ``if TYPE_CHECKING:``, tests and
   migrations, and fails on an import that breaks it. Its scope grows as each item under Remaining Work is fixed,
   until it covers the whole core, so that a new upward import fails the tests on the day that it is written.
7. **The split itself is a packaging step**: a ``pyproject.toml`` for the three packages, a release, and a dependency
   on it. App labels, migrations, table names and Celery task names stay as they are, so no database or deployment
   changes.

Remaining Work
--------------
These imports must go before the core can be packaged. Each is listed with the way rule 3 or 4 removes it.

- **The Secret broker** imports nine apps' models, to find what uses a Secret. Each of those apps should declare its
  dependents of a Secret to the SAM registry.
- **The Custom Domain broker and its usage report** import the LLMClient and Proxy apps, and **the auth token broker**
  imports the LLMClient app: SAM registry or services.
- **The Secret contract** imports the dashboard: a service.
- **The docs app** imports the api app's urls and SAM contract, and **the infrastructure startup check** imports the
  tool runner's encryption: services, or moves into the core when they depend on nothing above it.
- **``smarter.lib`` and ``smarter.common``**: ``lib/django/request.py``, ``lib/manifest/broker/abstract_broker_class.py``
  and ``common/helpers/url_helpers.py`` import the prompt and api apps. The test helpers in ``lib/unittest``
  (``cli_brokers``, ``resource_views``, ``runner``) import the api, dashboard and llmtool apps, and belong with the
  apps whose tests use them.
- **The project's modules**: twelve core task modules import ``smarter.workers`` (rule 5), the docs app imports
  ``smarter.urls``, and the admin site imports ``smarter.__version__``.
- **Type-only imports.** ``platform/services.py`` names the types of a few services' arguments and results under
  ``if TYPE_CHECKING:``, from higher apps. They cost nothing at run time, but a package type-checked on its own can't
  resolve them, so before the split they become protocols or types of the core.

Alternatives Considered
-----------------------
- **Split now.** Rejected: the imports above would have to be removed first anyway, and a separate package adds a
  release to every change of the core, a cost worth paying only when somebody uses the package.
- **A convention without a test.** Rejected: the account app's imports were made under a convention, one reasonable
  shortcut at a time.
- **import-linter's layers contract.** A good tool for the same rule. The ast guard was already written and tested, and
  covers the one exception that the rule needs (the lower apps' ``admin.py`` registering with the admin site); it can
  be replaced if the rules grow.

Consequences
------------
**Positive:**

- Splitting the core costs a packaging change, at any time, instead of a refactoring.
- The core's dependencies are explicit and checked: every upward need is a named service or a registered broker, and
  the platform refuses to start without its provider.
- Each layer can be read, tested and reasoned about without the layers above it.

**Negative:**

- A service is one step of indirection: reading the core, you follow a name to an ``AppConfig`` to find the code.
- The registries are filled when Django's apps are ready, so the core's code that uses them can't run earlier.
- Until the guard covers the whole core, the boundary outside account is kept by review alone.

Related ADRs
------------
- :doc:`ADR-001: Django <001-django>`
- :doc:`ADR-015: Dependency Management <015-dependency-management>`
- :doc:`ADR-024: Broker Model <024-broker-model>`
- :doc:`ADR-030: Operational and Infrastructure Task Queues <030-task-queues>`
- :doc:`ADR-033: Don't Repeat Yourself <033-dry>`
