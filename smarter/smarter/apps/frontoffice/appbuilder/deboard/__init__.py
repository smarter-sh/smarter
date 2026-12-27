"""
Deboard: how a user takes an app out of Smarter, with all of its data, and then removes it (ADR-052, ADR-054).

An app belongs to the user who built it. A user must be able to leave with everything: the app's files, the tables of
its databases, and the documents in its file stores. The ``deboard`` package exports all of this as one zip archive.
Once the user has downloaded the archive, they can delete the app's resources from the platform.

**How it works**

1. **The user requests the archive**, on the page of the project.
   :mod:`~smarter.apps.frontoffice.appbuilder.deboard.state` records the request in Redis.
2. **A Celery worker builds the archive.** Dumping a database may take several minutes, so the work is done by
   :mod:`smarter.apps.frontoffice.appbuilder.tasks.deboard`, in the background. The page displays the progress.

   - :mod:`~smarter.apps.frontoffice.appbuilder.deboard.differences` compares the app's files with the platform. A
     resource that was changed in the web console differs from its manifest, and the archive's README lists such
     differences.
   - :mod:`~smarter.apps.frontoffice.appbuilder.deboard.resources` finds the Databases and FileStores that belong to the
     app.
   - :mod:`~smarter.apps.frontoffice.appbuilder.deboard.archive` writes the zip file, and uploads it to private storage.

3. **The user downloads the archive**, with a link that works for one hour. Private storage deletes the archive after
   one day.
4. **The user removes the app**, if they want to. :mod:`~smarter.apps.frontoffice.appbuilder.deboard.removal` deletes
   the app's resources, and refuses to do so until the user has downloaded the app's current data.
"""
