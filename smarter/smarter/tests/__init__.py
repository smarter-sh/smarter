"""
The project's own tests, and the test code that reaches into the apps.

Its ``test_*`` modules test the project as a whole: its settings, entrypoints and services, and the rules
that every app follows, e.g. :mod:`~smarter.tests.test_core_layering`.

Its other modules are the test code that knows the apps, which :mod:`smarter.lib`, the framework the apps are
built on, may not import:

- :mod:`~smarter.tests.runner`: the test runner, ``TEST_RUNNER``, which cleans up after the apps' tests and
  keeps them off real infrastructure.
- :mod:`~smarter.tests.resource_views`: the mixin that tests a resource's console pages and its web console
  api.
- :mod:`~smarter.tests.cli_brokers`: the mixin that takes a manifest kind through every command of the cli api.

The test helpers that know no app are in :mod:`smarter.lib.unittest`.
"""
