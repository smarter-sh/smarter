"""
Live updates: how the page of a project displays each change when it happens (:doc:`ADR-055 </adr/055-live-events>`).

Much of the work on an app happens in the background: a Celery worker saves a manifest, the team completes a step, or
Smarter verifies the DNS record of an LLMClient. The ``live`` package notifies the user's browser of each change, so
that the page is current without being reloaded.

**How it works**

For example, App Builder writes a manifest:

1. The Celery worker that saves the manifest sends the Django signal ``app_file_saved``.
2. :mod:`~smarter.apps.frontoffice.appbuilder.live.receivers` converts the signal into an event, and publishes the event
   through Redis.
3. :mod:`smarter.lib.django.http.event_stream` delivers the event to the browser of the project's owner, over a
   connection that remains open.
4. The page requests the changed data from the API, and displays it.

:mod:`~smarter.apps.frontoffice.appbuilder.live.contract` defines the event. An event identifies the part of the project
that changed, and contains none of the data. The page gets the data from the API, which verifies that the user may read
it.
"""
