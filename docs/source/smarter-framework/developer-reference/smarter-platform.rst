The Platform App
================

Smarter's Django apps are built in layers, and each layer imports only from itself and the layers below it. The
platform app, :mod:`smarter.apps.core.platform`, is at the bottom with the other core apps that every app needs:
annotation, docs, infrastructure and journal. The account app, identity and tenancy, sits on them. The SAM engine,
:mod:`smarter.apps.core.manifest`, sits on the account app, because every resource is owned by a user, and
:mod:`smarter.apps.core.identity`, the Account, User and Budget manifests, sits on the engine. Everything else sits
on top: drf (the API keys), secret and customdomain, then the back-office apps, then the front-office apps. A layer that
imported from above would tie the whole platform into a single knot, in which no app could be loaded, tested or
understood without the rest.

Some work still has to cross from a lower layer to a higher one. Account's Download My Data writes each resource's
manifest, which only that resource's broker can build, and deleting a user means finding every resource that the user
owns, of every kind. So the higher apps register what they offer with the platform app when Django starts, and the
lower apps ask the platform for it by name. The account app never learns which apps exist.

The Base AppConfig
------------------

Every Smarter Django app's ``AppConfig`` subclasses
:class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`. An app's ``apps.py`` declares only its dotted
name and its name in the Django admin, both from its ``const.py``, and, for a SAM resource app, its
feature flag. The app's ``presentation_app_name`` is marked with ``gettext_noop`` in ``const.py``, and
translated where it is shown, so the Django admin shows the app's name in the user's language.

.. code-block:: python

    from django.utils.text import format_lazy
    from django.utils.translation import gettext_lazy as _

    from smarter.common.conf import smarter_settings
    from smarter.apps.core.platform.app_config import SmarterAppConfig

    from .const import namespace, presentation_app_name


    class GuardrailConfig(SmarterAppConfig):
        name = f"smarter.apps.{namespace}"
        verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
        enabled_setting = "app_guardrail_enable"

Its ``ready()`` imports the app's ``receivers`` and ``signals`` modules, or the
``ready_modules`` that the app names, and logs that the app is ready. If the app's feature flag is
false, it imports nothing, so none of its receivers are connected, and logs the environment variable
that turns it on. An app that has more to do once it is ready overrides ``on_ready()``. See
:doc:`/smarter-framework/smarter-manifests/sam-apps`.

.. automodule:: smarter.apps.core.platform.app_config
   :members:

The Brokers of the SAM Kinds
----------------------------

Each app that owns a kind of :doc:`manifest <../smarter-manifests>` names its broker in its ``AppConfig``:

.. code-block:: python

    class GuardrailConfig(SmarterAppConfig):
        sam_brokers = {
            SAMKinds.GUARDRAIL.value: "smarter.apps.backoffice.guardrail.manifest.brokers.guardrail.SAMGuardrailBroker",
        }

:class:`~smarter.apps.core.platform.app_config.SmarterAppConfig` registers it when the app is ready, and the cli api, the dashboard
and the account app find a kind's broker with :func:`~smarter.apps.core.platform.sam.registry.get_broker`. A kind of
``SAMKinds`` that no app registers fails Django's system check, ``smarter.E001``, so a server never starts with a kind
that the api can't serve.

.. automodule:: smarter.apps.core.platform.sam.registry
    :members:

.. automodule:: smarter.apps.core.platform.sam.schemas
    :members:

The Services
------------

A function that a lower app needs from a higher one, e.g. the url of a resource's detail, which the dashboard serves,
is a service. The higher app provides it in its ``AppConfig``, and the lower app calls it through the service's
accessor, a function of the registry with the service's own signature, e.g.
:func:`~smarter.apps.core.platform.services.resolve_secret`, so that mypy checks every call. A service that no app
provides fails the system check ``smarter.E002``. A lower app that needs the model of a higher app's SAM kind gets it
from the registry of brokers, with :func:`~smarter.apps.core.platform.sam.registry.get_model`. It never names a higher
app's model or module in a string, which the guard tests check.

A function that needs nothing from a higher app is no service: it belongs in ``smarter/lib``, where every app may
import it, as :func:`~smarter.lib.manifest.parsing.manifest_to_yaml` does.

To add a service, give it a name in ``SERVICES``, an accessor beside the others, and an entry in the ``services`` of
the providing app's ``AppConfig``.

.. automodule:: smarter.apps.core.platform.services
    :members:

System Checks
-------------

.. automodule:: smarter.apps.core.platform.checks
    :members:

.. automodule:: smarter.apps.core.platform.sam.checks
    :members:

The Admin Site
--------------

The Django admin site's rules are the account's: a staff user sees the rows of their own account. So the site,
:data:`~smarter.apps.core.account.admin.site.smarter_restricted_admin_site`, lives in the account app, and it is the
one thing in the account app that the lower apps may import, in their ``admin.py`` only, to register their models
on it. Django imports every ``admin.py`` after all the apps are loaded.

Keeping the Layers
------------------

``smarter/smarter/tests/test_core_layering.py`` parses the code of the account app and the apps below it. It fails
when the account app imports an app above it, and when an app below the account app imports it, or drf, secret or
customdomain. Their tests may import anything, and so may an import inside ``if TYPE_CHECKING:``, which only type
checkers read.

``smarter/smarter/tests/test_lib_layering.py`` keeps the framework, ``smarter.lib``, below every app. It parses all of
``smarter/smarter/lib``, its tests and ``if TYPE_CHECKING:`` blocks included, and fails on any import from
``smarter.apps``. A test of the framework's code uses fixtures that need no app, such as Django's own ``User`` model,
and a test of an app's code lives in that app.

The Metadata Model
------------------

:class:`~smarter.apps.core.platform.models.MetaDataModel` is the base class of every resource model: a name, a
description, a version, tags and annotations, on top of :class:`~smarter.lib.django.models.TimestampedModel`. It is
the platform app's, not the framework's, because its annotations are the annotation app's rows.
:class:`~smarter.apps.core.platform.serializers.MetaDataModelSerializer` serializes its fields for the apis.

.. automodule:: smarter.apps.core.platform.models
    :members:
    :undoc-members:

.. automodule:: smarter.apps.core.platform.serializers
    :members:

List Pagination, Search and Sorting
-----------------------------------

Every resource list in the web console, e.g. the Guardrail, Secret or Prompt list, shows one
page of resources at a time, with previous and next page buttons, a page number box, and a
search, and its column headers sort it. Its Django list api, in the
:doc:`web console api </smarter-framework/developer-reference/web-console-api>` at
``/api/web/<app>/listview/<owned|shared|all>/``, does the paging, the searching and the
sorting, so a search covers all of the resources that the user may list, and a sort orders all
of them, not only those of the page shown.

The api's optional query parameters are ``page``, from 1; ``page_size``, up to 100, and 25 by
default; ``search``, the text that a resource's name or description contains, ignoring case; and
``ordering``, the column to sort by, such as ``name``, or ``-name`` to sort it in descending
order. Without an ordering, the most recently updated resources come first. Its response
describes the page that it returns, alongside its ``objects``:

.. code-block:: json

    {
        "objects": [{"name": "my_guardrail", "...": "..."}],
        "pagination": {
            "page": 2,
            "pageSize": 25,
            "numPages": 3,
            "count": 61,
            "search": "guard",
            "ordering": "-name",
            "sortFields": ["category", "createdAt", "description", "name", "stage", "updatedAt"]
        }
    }

A page past the last is the last, and an invalid page or page size is the default. Every list
api implements this with :func:`~smarter.apps.core.platform.pagination.paginate_queryset`, through
:class:`~smarter.apps.core.account.api.web.listview.views.SmarterListApiView`, which also caches each page (see
:doc:`/smarter-resources/account/listview`).

Each list api names the columns that it can sort by, in camelCase as its ``objects`` name them,
and the model field that sorts each one, e.g. ``"apiKey": "api_key__name"`` for a Provider's API
key. Every list can sort by ``name``, ``description``, ``createdAt`` and ``updatedAt``
(:data:`~smarter.apps.core.platform.pagination.DEFAULT_SORT_FIELDS`), and most add the columns of their
own resource, such as a Guardrail's ``stage`` and ``category``. An unknown ordering is ignored,
and ``sortFields`` lists the columns that the api can sort by, so that the React list makes only
those column headers clickable. Each click on a header cycles its column through ascending,
descending and the default order, and returns the list to its first page. Resources whose column
has the same value are ordered by their primary key, so that each appears on exactly one page.

.. automodule:: smarter.apps.core.platform.pagination
    :members:
    :undoc-members:
    :show-inheritance:
