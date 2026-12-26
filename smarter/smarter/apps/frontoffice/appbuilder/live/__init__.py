"""
Stream the changes in an App Builder project to the web console in real time (:doc:`ADR-055 </adr/055-live-events>`).

- :mod:`~smarter.apps.frontoffice.appbuilder.live.receivers` converts selected Django signals into events, and publishes them
  through Redis. It runs in whichever process sent the signal, often a Celery worker.
- :mod:`~smarter.apps.frontoffice.appbuilder.live.contract` defines the event, and the family of streams that carries it.
- :mod:`smarter.lib.django.http.event_stream` delivers a project's events to its owner's browser.
"""
