"""
Deboard: take an app, and the data that Smarter keeps for it, out of Smarter (ADR-052 and ADR-054).

- :mod:`~smarter.apps.frontoffice.appbuilder.deboard.differences`: what the app's repository and the platform disagree on.
- :mod:`~smarter.apps.frontoffice.appbuilder.deboard.archive`: the one file that holds the repository, each Database's SQL
  and each FileStore's files.
- :mod:`~smarter.apps.frontoffice.appbuilder.deboard.state`: how far the file is, in Redis.
- :mod:`~smarter.apps.frontoffice.appbuilder.deboard.removal`: delete the app's resources, once the file was downloaded.

A worker makes the file (:mod:`smarter.apps.frontoffice.appbuilder.tasks.deboard`), because a dump may take minutes.
"""
