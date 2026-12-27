Management Commands
===================

The api app's ``manage.py`` commands are run in the server's container by administrators and by the platform's own
initialization:

- ``apply_manifest`` applies a manifest, from a file or a string, as a given user. It calls the kind's broker directly, so
  it needs no API key.
- ``initialize_waffle`` creates the Waffle feature switches that Smarter defines, each with its default, and deletes the
  ones that it no longer defines. A switch that already exists keeps its setting, unless you add ``--reset``.
- ``verify_dns_configuration`` checks the platform's DNS zones in the cloud provider, and creates the missing zones and
  delegations below the root domain.
- ``verify_api_v1_cli_endpoints`` sends real requests to the cli api with a temporary API key, and prints each response.
- ``export_cli_usage_schema`` writes the JSON Schema of the cli usage reports, from which the web console generates its
  TypeScript types.

.. toctree::
   :maxdepth: 1


   commands/apply_manifest
   commands/export_cli_usage_schema
   commands/initialize_waffle
   commands/verify_api_v1_cli_endpoints
   commands/verify_dns_configuration
