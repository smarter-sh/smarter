Smarter Unit Test Library
==============================

``smarter.lib.unittest`` is the foundation of Smarter's unit tests.

- ``SmarterTestBase`` is the base class of every test. It gives each test class a unique name and suffix for the
  resources that it creates, clears the cache before each class, and reads YAML, JSON and CSV test data.
- ``QueuedTasksPatcher`` keeps an app's Celery tasks from reaching a real worker during a test, and records the
  calls so that a test can check them.

Tests run without a transaction rollback, so each test deletes what it creates. See
:doc:`/smarter-framework/developer-reference/devops/test` for how to run the tests.

.. toctree::
   :maxdepth: 1
   :caption: Technical References

   unittest/base-classes
   unittest/queued-tasks
