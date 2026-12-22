The Platform App
================

Smarter's Django apps are built in layers, and each layer imports only from itself and the layers below it. The
platform app, :mod:`smarter.apps.core.platform`, is at the bottom with the other core apps that every app needs:
annotation, docs, infrastructure and journal. The account app sits on them, and everything else sits on the account
app: drf (the API keys), secret and customdomain, then the back-office apps, then the front-office apps. A layer that
imported from above would tie the whole platform into a single knot, in which no app could be loaded, tested or
understood without the rest.

Some work still has to cross from a lower layer to a higher one. Account's Download My Data writes each resource's
manifest, which only that resource's broker can build, and deleting a user means finding every resource that the user
owns, of every kind. So the higher apps register what they offer with the platform app when Django starts, and the
lower apps ask the platform for it by name. The account app never learns which apps exist.

The Brokers of the SAM Kinds
----------------------------

Each app that owns a kind of :doc:`manifest <../smarter-manifests>` names its broker in its ``AppConfig``:

.. code-block:: python

    class GuardrailConfig(SmarterAppConfig):
        sam_brokers = {
            SAMKinds.GUARDRAIL.value: "smarter.apps.backoffice.guardrail.manifest.brokers.guardrail.SAMGuardrailBroker",
        }

:class:`~smarter.lib.django.apps.SmarterAppConfig` registers it when the app is ready, and the cli api, the dashboard
and the account app find a kind's broker with :func:`~smarter.apps.core.platform.sam.registry.get_broker`. A kind of
``SAMKinds`` that no app registers fails Django's system check, ``smarter.E001``, so a server never starts with a kind
that the api can't serve.

.. automodule:: smarter.apps.core.platform.sam.registry
    :members:

The Services
------------

A function that a lower app needs from a higher one, e.g. the url of a resource's detail, which the dashboard serves,
is a service. The higher app provides it in its ``AppConfig``, and the lower app calls it through the service's
accessor, a function of the registry with the service's own signature, e.g.
:func:`~smarter.apps.core.platform.services.resolve_secret`, so that mypy checks every call. A service that no app
provides fails the system check ``smarter.E002``. A lower app that needs a higher app's model, rather than a function,
looks it up by name with :meth:`django.apps.apps.get_model`.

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
:data:`~smarter.apps.core.account.admin_site.smarter_restricted_admin_site`, lives in the account app, and it is the
one thing in the account app that the lower apps may import, in their ``admin.py`` only, to register their models
on it. Django imports every ``admin.py`` after all the apps are loaded.

Keeping the Layers
------------------

``smarter/smarter/tests/test_core_layering.py`` parses the code of the account app and the apps below it. It fails
when the account app imports an app above it, and when an app below the account app imports it, or drf, secret or
customdomain. Their tests may import anything, and so may an import inside ``if TYPE_CHECKING:``, which only type
checkers read.
