Smarter Journal
================

The Smarter Journal persists all platform http responses to one of a variety of backing services.
It is designed for long term storage of auditable platform data, and is optimized for read performance over write performance.

Enabling the Smarter Journal
----------------------------

The Smarter Journal is on by default: a new platform's ``enable_journal`` waffle switch is on, so it
keeps an audit trail of every api command and prompt from the start. The web console's dashboard
shows its activity in Recent Activity, page by page, newest first: the commands that change
something (apply, delete, deploy and undeploy), and the LLMClient prompts and Proxy requests, with
the tokens that each one used. Each user sees their own activity, a staff user sees that of every
user of their account, and a superuser sees everyone's. A row's timestamp is a link that opens its journal
entry, with its request and response, whose credentials and Secret values the journal redacted.
``GET /api/v1/journal/`` lists its entries. Turn it off, or on again, at run-time in the Django admin's
DJANGO-WAFFLE `Switches` page. It is not necessary to restart any services when enabling or disabling
the journal. ``manage.py initialize_waffle`` creates only the switches that don't exist, so a platform
whose journal was turned off keeps it off.

The usage reports of :doc:`Providers </smarter-resources/provider/reports>` and
:doc:`Proxies </smarter-resources/proxy/reports>` are built from the journal's entries and the token charges that
share their keys, so a platform whose journal is off has no breakdowns of its usage by user, account, API key or
source: a superuser sees only its totals. Each entry stores its request and its response as JSON. An entry is kept for ``SMARTER_PLATFORM_JOURNAL_RETENTION_MONTHS`` months,
12 by default, then deleted, with its request's charges, by the daily ``prune_journal_entries`` task. See
:doc:`/smarter-framework/smarter-api/smarter-journal`.

.. raw:: html

   <img src="https://cdn.smarter.sh/images/smarter-waffle-journal.png"
        style="width: 100%; height: auto; display: block; margin: 0 0 1.5em 0; border-radius: 0;"
        alt="Smarter Waffle Switch - Journal"/>

Django Log
----------------

The Smarter platform secondarily leverages Django Logs for short term archival of platform administration events.
These logs are provided as a convenience for Smarter platform administrators.

**Django Logs are not intended to be a source of auditable platform data** These are routinely purged as part of
normal platform self-maintenance tasks. Additionally, Django Logs are editable and deletable, directly from the
Django Admin console.


Application Logs
----------------

Smarter application logs, while ephemeral in nature, are highly configurable in order to provide real-time, granular
and verbose logging of targeted parts of the application stack. These logs are intended to provide real-time
diagnostics insights into application behavior, and are not intended to be a source of auditable platform data.

.. raw:: html

   <img src="https://cdn.smarter.sh/images/django-admin-waffle-switches.png"
        style="width: 100%; height: auto; display: block; margin: 0 0 1.5em 0; border-radius: 0;"
        alt="Django Admin - Waffle Switches"/>

See `Smarter Logging Configuration <../../configuration.html>`_ for details on configuring application logging.
