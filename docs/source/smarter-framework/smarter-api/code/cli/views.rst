Views
=====

These Django REST framework views answer the cli api's commands on resources, one view per command. All of them extend
``CliBaseApiView``, which authenticates the request with a Smarter API key or a web console session, parses the manifest,
and finds the broker of its kind, so that each view holds only what its command does.

- ``apply`` creates or updates a resource from a YAML manifest. ``delete`` removes one.
- ``get`` lists the resources of a kind. ``describe`` returns one resource as a manifest.
- ``deploy`` and ``undeploy`` start and stop serving a deployable resource, such as an
  :doc:`LLMClient </smarter-resources/smarter-llmclient>`.
- ``logs`` returns a resource's logs, for the kinds that have them.
- ``manifest`` returns an example manifest of a kind, and ``schema`` its JSON Schema. Both are public, so an editor or a
  coding agent can read them without an API key.

Every response is JSON, and every command on a resource is recorded in the
:doc:`Smarter Journal </smarter-framework/smarter-api/smarter-journal>`.

.. toctree::
   :maxdepth: 1

   views/base
   views/apply
   views/delete
   views/deploy
   views/describe
   views/get
   views/logs
   views/manifest
   views/schema
   views/undeploy
