manage.py Commands
===================

.. toctree::
   :maxdepth: 1

   commands/add_account_contact
   commands/aggregate_charges
   commands/create_account
   commands/create_api_key
   commands/create_smarter_admin
   commands/create_user
   commands/delete_account_contact
   commands/delete_retired_examples
   commands/get_accounts
   commands/initialize_account
   commands/initialize_llm_prices
   commands/initialize_platform
   commands/initialize_proxy_report_lists
   commands/load_from_github
   commands/merge_duplicate_users
   commands/migrations_backfill_journal_charges
   commands/reset_cache
   commands/send_slack_invitation_email
   commands/send_welcome_email

``load_from_github`` applies the platform's example resources, from the :doc:`example manifests repository </smarter-framework/smarter-manifests/example-manifests>`, and ``delete_retired_examples`` deletes those whose manifests were removed from it.
