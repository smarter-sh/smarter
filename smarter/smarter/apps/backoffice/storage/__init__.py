"""
The storage app: managed databases and file storage for the applications that users build with Smarter (ADR-054).

The app implements two SAM kinds. A ``Database`` is a dedicated MariaDB database, and a ``FileStore`` is a dedicated
folder in the platform's private object storage bucket. Both have a size limit, and a lifecycle that determines when
their data is deleted.
"""
