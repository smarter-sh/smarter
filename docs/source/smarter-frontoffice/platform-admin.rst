Platform Administration
=======================

The Django app :mod:`smarter.apps.frontoffice.platform_admin` sets up a whole Smarter platform, and keeps it current.

``manage.py initialize_platform`` prepares a new platform: its admin user and account, then the built-in providers, the
example resources and Stackademy, in the order in which they depend on each other. Every deployment runs it again, so a
platform also receives what a new release adds. ``initialize_account`` gives an account its own copy of the example
applications.

Both use ``load_from_github``, which applies the manifests of a GitHub repository, such as the
:doc:`example manifests repository </smarter-framework/smarter-manifests/example-manifests>`. ``delete_retired_examples``
deletes the examples whose manifests were removed from it.

These commands create resources of every kind, so the app sits above all the others, and nothing imports it.

.. toctree::
   :maxdepth: 1

   /smarter-resources/account/commands/create_smarter_admin
   /smarter-resources/account/commands/delete_retired_examples
   /smarter-resources/account/commands/initialize_account
   /smarter-resources/account/commands/initialize_platform
   /smarter-resources/account/commands/load_from_github
   /smarter-resources/account/commands/migrations_backfill_journal_charges

rename_stackademy_resources
---------------------------

.. automodule:: smarter.apps.frontoffice.platform_admin.management.commands.rename_stackademy_resources
    :members:
    :undoc-members:
    :show-inheritance:
