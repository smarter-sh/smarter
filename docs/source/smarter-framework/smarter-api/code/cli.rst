CLI
===

The cli api is the set of endpoints under ``/api/v1/cli/`` through which programs manage Smarter's resources. The
``smarter`` command-line interface calls it, and so do the SDKs. Each command has one url, e.g. ``apply/`` or
``describe/<kind>/``, that works for every kind of :doc:`manifest </smarter-framework/smarter-manifests>`.

Two parts share the work. A **view** handles the HTTP request: it authenticates the caller, reads the manifest and works
out its kind. The kind's **broker** then does what the command asks, e.g. creates or updates the resource's rows in the
database. ``Brokers.get_broker()`` finds the broker for a kind, whatever its upper and lower case. The class at the end of
this page holds the names of the urls, for Django's ``reverse()``. The url patterns themselves are on
:doc:`CLI URLs </smarter-framework/smarter-api/cli>`.

.. toctree::
   :maxdepth: 1

   cli/brokers
   cli/views

.. autoclass:: smarter.apps.backoffice.api.v1.cli.urls.ApiV1CliReverseViews
   :members:
   :undoc-members:
   :show-inheritance:
