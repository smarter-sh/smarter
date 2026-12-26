"""
The infrastructure app's ``manage.py`` commands, which operators, the Helm chart and the Makefile run.

- :mod:`~smarter.apps.core.infrastructure.management.commands.email_job_log`: email the log of a finished Kubernetes
  Job, e.g. the database backup, and optionally post its outcome to Slack.
- :mod:`~smarter.apps.core.infrastructure.management.commands.export_chart_credentials`: write the file that tells the
  Helm chart which pods may hold each credential.
- :mod:`~smarter.apps.core.infrastructure.management.commands.sync_infrastructure_inventory`: compare the ledger of
  cloud resources with the Kubernetes cluster, and correct it.
"""
