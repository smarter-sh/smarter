Models
========

``TimestampedModel`` is the abstract base class of Smarter's Django models. It gives a model:

- ``created_at`` and ``updated_at`` timestamps, and the time that has passed since the last update;
- a **hashed id**, which stands in for the primary key in the urls that people see, and a **record locator**, a string that
  finds the row again;
- validation each time that it is saved;
- ``get_cached_object()`` and ``get_cached_objects()``, which read rows through the Redis cache.

The utilities serve the code that applies manifests. They clean and convert the dictionaries that manifests hold, and set
only the fields whose values changed, so that applying an unchanged manifest saves nothing.

.. toctree::
   :maxdepth: 1

   models/timestamped_model
   models/utils
