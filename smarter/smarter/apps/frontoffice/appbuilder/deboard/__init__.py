"""
Deboard: export an app, including the data that Smarter stores for it, and remove it from Smarter (ADR-052, ADR-054).

- :mod:`~smarter.apps.frontoffice.appbuilder.deboard.differences`: detects differences between the app's repository and
  the platform.
- :mod:`~smarter.apps.frontoffice.appbuilder.deboard.resources`: finds the platform resources that belong to the app.
- :mod:`~smarter.apps.frontoffice.appbuilder.deboard.archive`: builds the zip archive, which contains the repository, an
  SQL dump of each Database, and the files of each FileStore.
- :mod:`~smarter.apps.frontoffice.appbuilder.deboard.state`: tracks the progress of the archive in Redis.
- :mod:`~smarter.apps.frontoffice.appbuilder.deboard.removal`: deletes the app's resources after the archive has been
  downloaded.

The archive is built by a Celery task (:mod:`smarter.apps.frontoffice.appbuilder.tasks.deboard`), because dumping a
database may take several minutes.
"""
