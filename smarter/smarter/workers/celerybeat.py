"""
The schedule of the platform's periodic tasks, which Celery Beat reads.

.. code-block:: console

    celery -A smarter.workers.celerybeat beat --loglevel=info

Beat doesn't execute the tasks. It sends each one by name to a queue when it is due, and a worker executes it. The
scheduler is RedBeat, which stores the schedule in Redis. See :mod:`smarter.settings.base.celery`.

Like :mod:`smarter.workers.celery`, the module selects the Django settings before it imports the Celery app.

**How to schedule a task**

Add an entry to ``app.conf.beat_schedule``. Its fields are:

- ``task``: the name that the task declares in ``@app.task(name=...)``.
- ``schedule``: a ``timedelta`` for an interval, or a ``crontab`` for a time of day.
- ``options``: :data:`OPERATIONAL` or :data:`INFRASTRUCTURE`, whichever queue the task itself declares.
"""

import os
from datetime import timedelta

from celery.schedules import crontab

from smarter.common.conf import smarter_settings

# Set the default Django settings module for the 'celery' program, and then instantiate the Celery
# singleton: importing the Celery app reads the Django settings, so the imports must follow. The default is
# the module of the environment that smarter_settings name (SMARTER_ENVIRONMENT), as manage.py, asgi.py and
# wsgi.py choose it, so that beat needs no DJANGO_SETTINGS_MODULE of its own. One that is set still wins.
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "smarter.settings." + smarter_settings.environment)

# after the Celery app, which configures Django: the dashboard's constants read the platform's version.
from smarter.apps.backoffice.console.dashboard.const import (  # noqa: E402
    SLACK_ACTIVITY_REFRESH_INTERVAL,
)

# pylint: disable=wrong-import-position,unused-import
from smarter.lib.celery_conf import APP as app  # noqa: E402

# Each entry names the queue of its task, the same queue that the task's @app.task declares,
# because beat sends a task by name, without importing it. A queue that no worker consumes is
# not created, and Redis drops its messages.
OPERATIONAL = {"queue": smarter_settings.app_llmclient_tasks_celery_task_queue}
"""The options of an operational task: the queue that ``smarter-worker`` consumes."""

INFRASTRUCTURE = {"queue": smarter_settings.app_infrastructure_tasks_celery_task_queue}
"""The options of an infrastructure task: the queue that ``smarter-worker-infrastructure`` consumes."""

app.conf.beat_schedule = {
    "aggregate-prompt-history": {
        "task": "smarter.apps.prompt.tasks.aggregate_prompt_history",
        "schedule": timedelta(hours=12),
        "options": OPERATIONAL,
    },
    "aggregate-charges": {
        "task": "smarter.apps.account.tasks.aggregate_records",
        "schedule": timedelta(hours=1),
        "options": OPERATIONAL,
    },
    "send-slack-invitation-emails": {
        "task": "smarter.apps.account.tasks.send_slack_invitation_emails",
        "schedule": timedelta(hours=1),
        "options": OPERATIONAL,
    },
    "delete-expired-data-exports": {
        "task": "smarter.apps.account.tasks.delete_expired_data_exports",
        "schedule": timedelta(hours=6),
        "options": OPERATIONAL,
    },
    "evaluate-budget-constraints": {
        "task": "smarter.apps.account.tasks.evaluate_budget_constraints",
        "schedule": timedelta(hours=1),
        "options": OPERATIONAL,
    },
    "fail-lost-orchestration-runs": {
        "task": "smarter.apps.orchestrator.tasks.fail_lost_orchestration_runs",
        "schedule": timedelta(minutes=10),
        "options": OPERATIONAL,
    },
    "charge-llmhost-computes": {
        "task": "smarter.apps.llmhost.tasks.charge_llmhost_computes",
        "schedule": timedelta(hours=1),
        "options": OPERATIONAL,
    },
    "plan-doodles": {
        "task": "smarter.apps.doodle.tasks.plan_doodles",
        "schedule": timedelta(hours=6),
        "options": OPERATIONAL,
    },
    "prune-journal-entries": {
        "task": "smarter.lib.journal.tasks.prune_journal_entries",
        "schedule": timedelta(days=1),
        "options": OPERATIONAL,
    },
    "purge-prompt-history": {
        "task": "smarter.apps.prompt.tasks.purge_prompt_history",
        "schedule": timedelta(days=1),
        "options": OPERATIONAL,
    },
    "purge-app-projects": {
        "task": "smarter.apps.appbuilder.tasks.purge_app_projects",
        "schedule": timedelta(days=1),
        "options": OPERATIONAL,
    },
    "purge-visitor-profiles": {
        "task": "smarter.apps.visitor.tasks.purge_visitor_profiles",
        "schedule": timedelta(days=1),
        "options": OPERATIONAL,
    },
    "purge-guardrail-events": {
        "task": "smarter.apps.guardrail.tasks.purge_guardrail_events",
        "schedule": timedelta(days=1),
        "options": OPERATIONAL,
    },
    "refresh-llmhost-status": {
        "task": "smarter.apps.llmhost.tasks.refresh_llmhost_status",
        "schedule": timedelta(minutes=5),
        "options": INFRASTRUCTURE,
    },
    "reconcile-llmhost-computes": {
        "task": "smarter.apps.llmhost.tasks.reconcile_llmhost_computes",
        "schedule": timedelta(minutes=5),
        "options": INFRASTRUCTURE,
    },
    "reconcile-vectorstores": {
        "task": "smarter.apps.vectorstore.tasks.reconcile_vectorstores",
        "schedule": timedelta(minutes=5),
        "options": INFRASTRUCTURE,
    },
    "maintain-vectorstores": {
        "task": "smarter.apps.vectorstore.tasks.maintain_vectorstores",
        "schedule": timedelta(hours=1),
        "options": INFRASTRUCTURE,
    },
    "delete-orphan-dns-records": {
        "task": "smarter.apps.llmclient.tasks.delete_orphan_dns_records.delete_orphan_dns_records",
        "schedule": timedelta(days=1),
        "options": INFRASTRUCTURE,
    },
    "sync-infrastructure-inventory": {
        "task": "smarter.apps.infrastructure.tasks.sync_infrastructure_inventory",
        "schedule": timedelta(minutes=15),
        "options": INFRASTRUCTURE,
    },
    "refresh-mcpclients": {
        "task": "smarter.apps.mcpclient.tasks.refresh_mcpclients",
        "schedule": timedelta(hours=1),
        "options": OPERATIONAL,
    },
    # each Catalog with a source is loaded again every refreshMinutes, of which five is the shortest.
    "load-due-catalogs": {
        "task": "smarter.apps.catalog.tasks.load_due_catalogs",
        "schedule": timedelta(minutes=5),
        "options": OPERATIONAL,
    },
    # the databases and files of users' apps: how full they are, whose time has come, and their nightly backup.
    "measure-app-storage": {
        "task": "smarter.apps.storage.tasks.measure_storage",
        "schedule": timedelta(hours=1),
        "options": OPERATIONAL,
    },
    "check-app-storage-lifecycles": {
        "task": "smarter.apps.storage.tasks.check_storage_lifecycles",
        "schedule": crontab(hour=6, minute=30),
        "options": OPERATIONAL,
    },
    "backup-app-databases": {
        "task": "smarter.apps.storage.tasks.backup_databases",
        "schedule": crontab(hour=3, minute=15),
        "options": OPERATIONAL,
    },
    # a request for approval of a tool call that nobody decided in time is denied, and its prompt finishes.
    "expire-tool-call-approvals": {
        "task": "smarter.apps.llmtool.tasks.expire_tool_call_approvals",
        "schedule": timedelta(minutes=5),
        "options": OPERATIONAL,
    },
    "check-extension-updates": {
        "task": "smarter.apps.llmtool.tasks.check_extension_updates",
        "schedule": timedelta(days=1),
        "options": OPERATIONAL,
    },
    "send-proxy-month-end-reports": {
        "task": "smarter.apps.proxy.tasks.send_month_end_reports",
        # the 1st of each month, UTC, once the last day's requests are recorded.
        "schedule": crontab(minute=0, hour=6, day_of_month=1),
        "options": OPERATIONAL,
    },
    "index-smarter-project": {
        "task": "smarter.apps.mcpserver.tasks.index_repositories",
        "schedule": timedelta(hours=1),
        "options": OPERATIONAL,
    },
    # the worker holds the Slack bot token, and the app reads what it caches (ADR-038).
    "refresh-slack-activity": {
        "task": "smarter.apps.dashboard.tasks.refresh_slack_activity",
        "schedule": timedelta(seconds=SLACK_ACTIVITY_REFRESH_INTERVAL),
        "options": OPERATIONAL,
    },
}
app.conf.beat_schedule_filename = "/home/smarter_user/data/celery/celerybeat-schedule"

__all__ = ["app"]
