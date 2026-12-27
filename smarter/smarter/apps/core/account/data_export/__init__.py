"""
Download My Data: a zip file of the manifests of every resource that a user owns, which the user receives by email.

- :mod:`~smarter.apps.core.account.data_export.export` creates an export, step by step, and deletes it when it has
  expired.
- :mod:`~smarter.apps.core.account.data_export.contract` contains the api models with which a client starts an export
  and follows its progress.

An export runs in a Celery task, which :func:`smarter.apps.core.account.tasks.queue.queue_create_data_export` queues.
"""
